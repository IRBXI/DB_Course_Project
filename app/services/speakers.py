from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from app.models.access import Actor, Role
from app.models.conferences import DecisionRecord
from app.models.errors import Conflict, Forbidden, InvalidInput, NotFound
from app.models.speakers import (
    Presentation,
    PresentationDetails,
    RequirementCheck,
    SpeakerApplication,
    SpeakerStatus,
)
from app.services.access import AuthorizationService as Access

if TYPE_CHECKING:
    from app.repositories.postgres.speakers import PostgresPresentationRepository
    from app.repositories.postgres.speakers import PostgresSpeakerApplicationRepository
    from app.services.conferences import ConferenceManagementService
    from app.services.registrations import AttendeeRegistrationService


class SpeakerManagementService:
    def __init__(
        self,
        repository: PostgresSpeakerApplicationRepository,
        presentations: PostgresPresentationRepository,
        conferences: ConferenceManagementService,
        registrations: AttendeeRegistrationService,
        access: Access,
    ):
        self.repository = repository
        self.presentations = presentations
        self.conferences = conferences
        self.registrations = registrations
        self.access = access

    async def create(
        self,
        actor: Actor,
        conference_id: UUID,
        details: PresentationDetails,
        registration_id: UUID | None,
        topic: str | None,
    ) -> SpeakerApplication:
        if Role.SPEAKER not in actor.roles and not await self.access.is_assigned(
            actor.id, Role.SPEAKER, conference_id
        ):
            raise Forbidden("The account must be eligible to submit a speaker application.")
        await self.conferences.for_speaker(conference_id)
        registration = await self.registrations.for_speaker(actor, conference_id, registration_id)
        await self.access.enroll(actor, Role.SPEAKER, conference_id)
        application = await self.repository.add(
            conference_id, actor.id, registration.id, topic or details.title, details
        )
        if application is None:
            raise Conflict("You already have a speaker application for this conference.")
        presentation_id = await self.presentations.add(application)
        return replace(application, presentation_id=presentation_id)

    async def own(
        self, actor: Actor, application_id: UUID, *, lock: bool = False
    ) -> SpeakerApplication:
        application = await self._get(application_id, lock=lock)
        Access.require_owner(actor, application.speaker_id)
        await self.access.require_assignment(actor, Role.SPEAKER, application.conference_id)
        return application

    async def edit(
        self, actor: Actor, application_id: UUID, changes: dict[str, object]
    ) -> SpeakerApplication:
        # Conference locks always precede application locks.
        old = await self.own(actor, application_id)
        await self.conferences.for_speaker(old.conference_id)
        application = await self.own(actor, application_id, lock=True)
        self._require_editable(application)
        topic = changes.pop("topic", application.topic)
        details = replace(application.presentation, **changes)
        application = replace(application, topic=topic or details.title, presentation=details)
        await self.repository.change(application)
        await self.presentations.save(application_id, details)
        return application

    async def submit(self, actor: Actor, application_id: UUID) -> SpeakerApplication:
        old = await self.own(actor, application_id)
        requirements = await self.conferences.for_speaker(old.conference_id)
        application = await self.own(actor, application_id, lock=True)
        self._require_editable(application)
        await self.registrations.for_speaker(
            actor, application.conference_id, application.registration_id
        )
        if (
            any(rule.materials_required for rule in requirements)
            and not application.presentation.materials_url
        ):
            raise InvalidInput("This conference requires additional materials.")
        await self.repository.replace_checks(
            application.id,
            tuple(rule.id for rule in requirements if rule.id is not None),
        )
        application = replace(application, status=SpeakerStatus.SUBMITTED, moderation_comment=None)
        await self.repository.set_status(application, actor.id)
        return application

    async def moderation_list(
        self,
        actor: Actor,
        conference_id: UUID,
        limit: int,
        offset: int,
        status: SpeakerStatus | None,
        newest: bool,
    ) -> list[SpeakerApplication]:
        await self.conferences.require_organizer(actor, conference_id)
        return await self.repository.for_conference(conference_id, limit, offset, status, newest)

    async def moderation_view(
        self, actor: Actor, application_id: UUID, *, lock: bool = False
    ) -> SpeakerApplication:
        application = await self._get(application_id, lock=lock)
        await self.conferences.require_organizer(actor, application.conference_id)
        if application.status == SpeakerStatus.DRAFT:
            raise NotFound("Speaker application not found.")
        return application

    async def moderate(
        self, actor: Actor, application_id: UUID, target: SpeakerStatus, comment: str | None
    ) -> SpeakerApplication:
        application = await self.moderation_view(actor, application_id, lock=True)
        if target not in {SpeakerStatus.ACCEPTED, SpeakerStatus.REJECTED, SpeakerStatus.REVISION}:
            raise InvalidInput("Unsupported moderation decision.")
        if application.status != SpeakerStatus.SUBMITTED:
            raise Conflict("A submitted application is required.")
        application = replace(application, status=target, moderation_comment=comment)
        await self.repository.set_status(application, actor.id)
        return application

    async def checks(self, actor: Actor, application_id: UUID) -> list[RequirementCheck]:
        await self.moderation_view(actor, application_id)
        return await self.repository.checks(application_id)

    async def decide_check(
        self, actor: Actor, application_id: UUID, requirement_id: UUID, passed: bool
    ) -> RequirementCheck:
        application = await self.moderation_view(actor, application_id, lock=True)
        if application.status != SpeakerStatus.SUBMITTED:
            raise Conflict("Criteria can be assessed while the application is being reviewed.")
        check = RequirementCheck(requirement_id, passed)
        if not await self.repository.save_check(application_id, check):
            raise NotFound("Requirement not found for this application.")
        return check

    async def decisions(
        self,
        actor: Actor,
        application_id: UUID,
        *,
        own: bool = False,
    ) -> list[DecisionRecord]:
        if own:
            await self.own(actor, application_id)
        else:
            await self.moderation_view(actor, application_id)
        return await self.repository.decisions(application_id)

    async def schedule(
        self,
        actor: Actor,
        presentation_id: UUID,
        room_id: UUID,
        starts_at: datetime,
        ends_at: datetime,
        speaker_ids: list[UUID],
    ) -> Presentation:
        presentation = await self.presentations.get(presentation_id)
        if presentation is None:
            raise NotFound("Presentation not found.")
        await self.conferences.require_organizer(actor, presentation.conference_id)
        await self.conferences.for_speaker(presentation.conference_id)
        conference = await self.conferences.get(presentation.conference_id)
        application = await self.moderation_view(actor, presentation.application_id, lock=True)
        if application.status != SpeakerStatus.ACCEPTED:
            raise Conflict("Only presentations from accepted applications can be scheduled.")
        if room_id not in {room.id for room in await self.conferences.rooms(conference.id, actor)}:
            raise InvalidInput("Choose a room at the conference venue.")
        speakers = tuple(sorted(set([application.speaker_id, *speaker_ids])))
        await self.access.require_people(speakers)
        for speaker_id in speakers:
            await self.access.add_assignment(speaker_id, Role.SPEAKER, conference.id)
            if not await self.access.is_assigned(speaker_id, Role.SPEAKER, conference.id):
                raise Conflict("A listed speaker has a revoked conference assignment.")
        presentation = replace(
            presentation,
            room_id=room_id,
            starts_at=starts_at,
            ends_at=ends_at,
            speaker_ids=speakers,
        )
        await self.presentations.schedule(presentation)
        return presentation

    async def scheduled(
        self,
        conference_id: UUID,
        starts_from: datetime | None,
        starts_before: datetime | None,
        limit: int,
        offset: int,
        newest: bool,
    ) -> list[Presentation]:
        await self.conferences.get(conference_id)
        if starts_from is not None and starts_before is not None and starts_from >= starts_before:
            raise InvalidInput("The end time must be after the start time.")
        return await self.presentations.list_scheduled(
            conference_id,
            starts_from,
            starts_before,
            limit,
            offset,
            newest,
        )

    async def _get(self, application_id: UUID, *, lock: bool = False) -> SpeakerApplication:
        application = await self.repository.get(application_id, lock=lock)
        if application is None:
            raise NotFound("Speaker application not found.")
        return application

    @staticmethod
    def _require_editable(application: SpeakerApplication) -> None:
        if application.status not in {SpeakerStatus.DRAFT, SpeakerStatus.REVISION}:
            raise Conflict("Only draft applications or applications under revision are editable.")
