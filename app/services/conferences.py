from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, cast
from uuid import UUID

from app.models.access import Actor, AssignmentStatus, Role, RoleAssignment
from app.models.conferences import (
    Conference,
    ConferenceRequest,
    ConferenceStatus,
    DecisionRecord,
    OptionTerms,
    RegistrationOption,
    RequestDetails,
    RequestStatus,
    Room,
    SpeakerRequirement,
    Venue,
)
from app.models.errors import Conflict, InvalidInput, NotFound
from app.services.access import AuthorizationService as Access

if TYPE_CHECKING:
    from app.repositories.postgres.conferences import PostgresConferenceConditionsRepository
    from app.repositories.postgres.conferences import PostgresConferenceManagementRepository
    from app.repositories.postgres.conferences import PostgresLocationRepository


class ConferenceManagementService:
    def __init__(
        self,
        repository: PostgresConferenceManagementRepository,
        conditions: PostgresConferenceConditionsRepository,
        locations: PostgresLocationRepository,
        access: Access,
    ) -> None:
        self.repository = repository
        self.conditions = conditions
        self.locations = locations
        self.access = access

    async def create_request(self, actor: Actor, details: RequestDetails) -> ConferenceRequest:
        Access.require_role(actor, Role.ORGANIZER)
        details = await self._resolve_city(details)
        await self._validate_venue(details)
        return await self.repository.add_request(actor.id, details)

    async def get_request(
        self, actor: Actor, request_id: UUID, *, lock: bool = False
    ) -> ConferenceRequest:
        if Role.CHAIR not in actor.roles:
            Access.require_role(actor, Role.ORGANIZER)
        request = await self.repository.get_request(request_id, lock=lock)
        if request is None:
            raise NotFound("Conference request not found.")
        if Role.CHAIR not in actor.roles:
            Access.require_owner(actor, request.organizer_id)
        return request

    async def list_requests(
        self,
        actor: Actor,
        status: RequestStatus | None,
        limit: int,
        offset: int,
        newest: bool,
    ) -> list[ConferenceRequest]:
        if Role.CHAIR in actor.roles:
            return await self.repository.list_requests(None, status, limit, offset, newest)
        Access.require_role(actor, Role.ORGANIZER)
        return await self.repository.list_requests(actor.id, status, limit, offset, newest)

    async def archive_request(self, actor: Actor, request_id: UUID) -> None:
        Access.require_role(actor, Role.ORGANIZER)
        request = await self.get_request(actor, request_id, lock=True)
        Access.require_owner(actor, request.organizer_id)
        if request.status not in {RequestStatus.DRAFT, RequestStatus.REJECTED}:
            raise Conflict("Only draft or rejected requests can be archived.")
        await self.repository.archive_request(request_id)

    async def change_request(
        self, actor: Actor, request_id: UUID, changes: dict[str, object]
    ) -> ConferenceRequest:
        Access.require_role(actor, Role.ORGANIZER)
        request = await self.get_request(actor, request_id, lock=True)
        Access.require_owner(actor, request.organizer_id)
        if request.status not in {RequestStatus.DRAFT, RequestStatus.REJECTED}:
            raise Conflict("Only draft or rejected requests can be edited.")
        if "city" in changes and "city_id" not in changes:
            changes = {**changes, "city_id": None}
        if "city_id" in changes and "city" not in changes:
            changes = {**changes, "city": None}
        details = replace(request.details, **changes)
        if "city" in changes or "city_id" in changes:
            details = await self._resolve_city(details)
        await self._validate_venue(details)
        request = replace(request, details=details)
        await self.repository.save_request(request, actor.id)
        return request

    async def venues(self, actor: Actor, request_id: UUID, limit: int, offset: int) -> list[Venue]:
        request = await self.get_request(actor, request_id)
        return await self.locations.find(
            request.details.city_id, request.details.min_capacity, limit, offset
        )

    async def submit_request(self, actor: Actor, request_id: UUID) -> ConferenceRequest:
        Access.require_role(actor, Role.ORGANIZER)
        request = await self.get_request(actor, request_id, lock=True)
        Access.require_owner(actor, request.organizer_id)
        if request.status not in {RequestStatus.DRAFT, RequestStatus.REJECTED}:
            raise Conflict("This request cannot be submitted.")
        if request.details.venue_id is None:
            raise InvalidInput("Select a venue before submitting the request.")
        await self._validate_venue(request.details)
        request = replace(
            request,
            status=RequestStatus.SUBMITTED,
            chair_comment=None,
            submitted_at=datetime.now(UTC),
        )
        await self.repository.save_request(request, actor.id)
        return request

    async def decide_request(
        self, actor: Actor, request_id: UUID, approve: bool, comment: str | None
    ) -> ConferenceRequest:
        Access.require_role(actor, Role.CHAIR)
        request = await self.get_request(actor, request_id, lock=True)
        if request.status != RequestStatus.SUBMITTED:
            raise Conflict("Only submitted requests can be decided.")
        status = RequestStatus.APPROVED if approve else RequestStatus.REJECTED
        request = replace(request, status=status, chair_comment=comment)
        await self.repository.save_request(request, actor.id)
        return request

    async def approvals(self, actor: Actor, request_id: UUID) -> list[DecisionRecord]:
        await self.get_request(actor, request_id)
        return await self.repository.approvals(request_id)

    async def publish(
        self,
        actor: Actor,
        request_id: UUID,
        options: list[tuple[UUID | None, OptionTerms]],
        requirements: list[SpeakerRequirement],
        schedule: dict[str, object],
    ) -> Conference:
        Access.require_role(actor, Role.ORGANIZER)
        request = await self.get_request(actor, request_id, lock=True)
        Access.require_owner(actor, request.organizer_id)
        details = request.details
        if request.status != RequestStatus.APPROVED or details.venue_id is None:
            raise Conflict("An approved request with a venue is required.")
        name = cast(str, schedule.get("name", details.topic))
        starts_at, ends_at = self._schedule_interval(
            name, cast(datetime | None, schedule.get("starts_at")),
            cast(datetime | None, schedule.get("ends_at")), details,
        )
        conference = await self.repository.add_conference(
            request, details.venue_id, name, starts_at, ends_at
        )
        if conference is None:
            raise Conflict("A conference already exists for this request.")
        await self.access.enroll(actor, Role.ORGANIZER, conference.id)
        approvals = await self.repository.approvals(request_id)
        if approvals:
            await self.access.add_assignment(approvals[0].person_id, Role.CHAIR, conference.id)
        await self._save_conditions(conference.id, options, requirements)
        return conference

    async def published(
        self,
        limit: int,
        offset: int,
        city: str | None,
        starts_from: date | None,
        starts_before: date | None,
        newest: bool,
    ) -> list[Conference]:
        if starts_from is not None and starts_before is not None and starts_from >= starts_before:
            raise InvalidInput("The end date must be after the start date.")
        return await self.repository.published(
            limit, offset, city, starts_from, starts_before, newest
        )

    async def get(self, conference_id: UUID, actor: Actor | None = None) -> Conference:
        conference = await self._conference(conference_id)
        if conference.status == ConferenceStatus.PUBLISHED:
            return conference
        if actor is not None:
            for role in (Role.CHAIR, Role.ORGANIZER):
                if await self.access.is_assigned(actor.id, role, conference_id):
                    return conference
        raise NotFound("Conference not found.")

    async def update_conditions(
        self,
        actor: Actor,
        conference_id: UUID,
        options: list[tuple[UUID | None, OptionTerms]],
        requirements: list[SpeakerRequirement],
        schedule: dict[str, object],
    ) -> Conference:
        conference = await self._conference(conference_id, lock=True)
        await self.require_organizer(actor, conference_id)
        if conference.status == ConferenceStatus.CANCELLED:
            raise Conflict("A cancelled conference cannot be edited.")
        if schedule:
            request = await self.repository.get_request(conference.request_id)
            if request is None:
                raise NotFound("Conference request not found.")
            name = cast(str, schedule.get("name", conference.name))
            starts_at, ends_at = self._schedule_interval(
                name,
                cast(datetime | None, schedule.get("starts_at", conference.starts_at)),
                cast(datetime | None, schedule.get("ends_at", conference.ends_at)),
                request.details,
            )
            conference = replace(conference, name=name, starts_at=starts_at, ends_at=ends_at)
            await self.repository.save_schedule(conference)
        await self._save_conditions(conference_id, options, requirements)
        return conference

    async def rooms(self, conference_id: UUID, actor: Actor | None = None) -> list[Room]:
        conference = await self.get(conference_id, actor)
        return await self.locations.rooms(conference.venue_id)

    async def assignments(self, actor: Actor, conference_id: UUID) -> list[RoleAssignment]:
        await self.require_organizer(actor, conference_id)
        return await self.access.assignments(conference_id)

    async def set_assignment(
        self,
        actor: Actor,
        conference_id: UUID,
        person_id: UUID,
        role: Role,
        status: AssignmentStatus,
    ) -> RoleAssignment:
        await self._conference(conference_id, lock=True)
        await self.require_organizer(actor, conference_id)
        if role not in {Role.ATTENDEE, Role.SPEAKER}:
            raise InvalidInput("Only attendee and speaker assignments can be changed here.")
        return await self.access.set_assignment(person_id, role, conference_id, status)

    @staticmethod
    def _schedule_interval(
        name: str, start: datetime | None, end: datetime | None, approved: RequestDetails
    ) -> tuple[datetime, datetime]:
        if not name or not name.strip():
            raise InvalidInput("Conference name is required.")
        if start is None and end is None:
            return approved.starts_at, approved.ends_at
        if start is None or end is None or end <= start:
            raise InvalidInput("Enter a valid conference interval with a start and an end.")
        if start < approved.starts_at or end > approved.ends_at:
            raise InvalidInput("Conference times must fall within the approved interval.")
        return start, end

    async def options(self, conference_id: UUID) -> list[RegistrationOption]:
        await self._require_published(conference_id)
        return await self.conditions.options(conference_id)

    async def speaker_requirements(self, conference_id: UUID) -> list[SpeakerRequirement]:
        await self._require_published(conference_id)
        return await self.conditions.requirements(conference_id)

    async def delete_option(self, actor: Actor, conference_id: UUID, option_id: UUID) -> None:
        await self._conference(conference_id, lock=True)
        await self.require_organizer(actor, conference_id)
        options = await self.conditions.options(conference_id)
        if len(options) == 1 and options[0].id == option_id:
            raise Conflict("Keep at least one registration option for the conference.")
        if not await self.conditions.delete_option(conference_id, option_id):
            raise NotFound("Registration option not found.")

    async def delete_requirement(
        self, actor: Actor, conference_id: UUID, requirement_id: UUID
    ) -> None:
        await self._conference(conference_id, lock=True)
        await self.require_organizer(actor, conference_id)
        if not await self.conditions.delete_requirement(conference_id, requirement_id):
            raise NotFound("Speaker requirement not found.")

    async def transition(
        self,
        actor: Actor,
        conference_id: UUID,
        action: str,
        comment: str | None,
    ) -> Conference:
        transitions = {
            "approve": (Role.CHAIR, {ConferenceStatus.PENDING}, ConferenceStatus.PUBLISHED),
            "reject": (Role.CHAIR, {ConferenceStatus.PENDING}, ConferenceStatus.REJECTED),
            "cancel": (
                Role.ORGANIZER,
                {ConferenceStatus.PUBLISHED, ConferenceStatus.PENDING},
                ConferenceStatus.CANCELLED,
            ),
            "redo": (
                Role.ORGANIZER,
                {ConferenceStatus.CANCELLED, ConferenceStatus.REJECTED},
                ConferenceStatus.PENDING,
            ),
        }
        role, allowed, target = transitions[action]
        conference = await self._conference(conference_id, lock=True)
        await self.access.require_assignment(actor, role, conference_id)
        if conference.status not in allowed:
            raise Conflict("This conference status transition is unavailable.")
        await self.repository.set_status(conference_id, target, actor.id, comment)
        return replace(conference, status=target)

    async def for_speaker(self, conference_id: UUID) -> list[SpeakerRequirement]:
        await self._require_published(conference_id, lock=True)
        return await self.conditions.requirements(conference_id)

    async def require_organizer(self, actor: Actor, conference_id: UUID) -> None:
        await self._conference(conference_id)
        await self.access.require_assignment(actor, Role.ORGANIZER, conference_id)

    async def _conference(self, conference_id: UUID, *, lock: bool = False) -> Conference:
        conference = await self.repository.get_conference(conference_id, lock=lock)
        if conference is None:
            raise NotFound("Conference not found.")
        return conference

    async def _require_published(self, conference_id: UUID, *, lock: bool = False) -> None:
        conference = await self._conference(conference_id, lock=lock)
        if conference.status != ConferenceStatus.PUBLISHED:
            raise NotFound("Conference not found.")

    async def _validate_venue(self, details: RequestDetails) -> None:
        if details.venue_id is None:
            return
        venue = await self.locations.get(details.venue_id)
        if venue is None:
            raise NotFound("Venue not found.")
        wrong_city = details.city_id is not None and venue.city_id != details.city_id
        if wrong_city or venue.capacity < details.min_capacity:
            raise InvalidInput("The venue does not match the request criteria.")

    async def _resolve_city(self, details: RequestDetails) -> RequestDetails:
        if details.city_id is None and details.city is None:
            return details
        city_id = details.city_id
        if city_id is None and details.venue_id is not None:
            venue = await self.locations.get(details.venue_id)
            if venue is None:
                raise NotFound("Venue not found.")
            city_id = venue.city_id
        matches = await self.locations.matching_cities(city_id, details.city)
        if not matches:
            raise InvalidInput("The city was not found or does not match the venue.")
        if len(matches) > 1:
            raise InvalidInput("More than one city has this name. Specify city_id.")
        city_id, city = matches[0]
        return replace(details, city_id=city_id, city=city)

    async def _save_conditions(
        self,
        conference_id: UUID,
        options: list[tuple[UUID | None, OptionTerms]],
        requirements: list[SpeakerRequirement],
    ) -> None:
        for option_id, terms in options:
            if option_id is not None:
                current = await self.conditions.option(option_id)
                if current is None or current.conference_id != conference_id:
                    raise NotFound("Registration option not found for this conference.")
                if current.terms.mode != terms.mode:
                    raise InvalidInput("An existing registration option keeps its type.")
            await self.conditions.put_option(conference_id, terms, option_id)
        for rule in requirements:
            if not await self.conditions.put_requirement(conference_id, rule):
                raise NotFound("Speaker requirement not found for this conference.")
