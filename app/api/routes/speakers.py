from uuid import UUID

from fastapi import APIRouter

from app.api.dependencies import ActorDep, Limit, Offset, ServicesDep
from app.api.schemas import (
    Decision,
    PresentationScheduleInput,
    ProgramEntry,
    RequirementCheckInput,
    SpeakerInput,
    SpeakerPatch,
    UtcDatetime,
)
from app.models.conferences import DecisionRecord
from app.models.speakers import (
    Presentation,
    PresentationDetails,
    RequirementCheck,
    SpeakerApplication,
    SpeakerStatus,
)

router = APIRouter(prefix="/speaker-applications", tags=["speakers"])
program = APIRouter(tags=["program"])
moderation = APIRouter(prefix="/moderation/speaker-applications", tags=["moderation"])


@router.post("", status_code=201)
async def create_application(
    data: SpeakerInput, actor: ActorDep, services: ServicesDep
) -> SpeakerApplication:
    details = PresentationDetails(
        data.title,
        data.abstract,
        str(data.materials_url) if data.materials_url else None,
        data.content,
    )
    return await services.speakers.create(
        actor, data.conference_id, details, data.registration_id, data.topic
    )


@router.get("/{application_id}")
async def application(
    application_id: UUID, actor: ActorDep, services: ServicesDep
) -> SpeakerApplication:
    return await services.speakers.own(actor, application_id)


@router.patch("/{application_id}")
async def edit_application(
    application_id: UUID, data: SpeakerPatch, actor: ActorDep, services: ServicesDep
) -> SpeakerApplication:
    changes = data.model_dump(exclude_unset=True)
    if changes.get("materials_url") is not None:
        changes["materials_url"] = str(data.materials_url)
    return await services.speakers.edit(actor, application_id, changes)


@router.post("/{application_id}/submit")
async def submit(
    application_id: UUID, actor: ActorDep, services: ServicesDep
) -> SpeakerApplication:
    return await services.speakers.submit(actor, application_id)


@router.get("/{application_id}/status")
async def status(
    application_id: UUID, actor: ActorDep, services: ServicesDep
) -> dict[str, SpeakerStatus]:
    item = await services.speakers.own(actor, application_id)
    return {"status": item.status}


@moderation.get("")
async def moderation_list(
    conference_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
    limit: Limit = 20,
    offset: Offset = 0,
    status: SpeakerStatus | None = None,
    newest: bool = False,
) -> list[SpeakerApplication]:
    return await services.speakers.moderation_list(
        actor, conference_id, limit, offset, status, newest
    )


@moderation.get("/{application_id}")
async def moderation_view(
    application_id: UUID, actor: ActorDep, services: ServicesDep
) -> SpeakerApplication:
    return await services.speakers.moderation_view(actor, application_id)


@moderation.post("/{application_id}/accept")
async def accept(
    application_id: UUID, actor: ActorDep, services: ServicesDep, data: Decision | None = None
) -> SpeakerApplication:
    return await services.speakers.moderate(
        actor,
        application_id,
        SpeakerStatus.ACCEPTED,
        data.comment if data else None,
    )


@moderation.post("/{application_id}/reject")
async def reject(
    application_id: UUID, actor: ActorDep, services: ServicesDep, data: Decision | None = None
) -> SpeakerApplication:
    return await services.speakers.moderate(
        actor,
        application_id,
        SpeakerStatus.REJECTED,
        data.comment if data else None,
    )


@moderation.post("/{application_id}/revision")
async def revision(
    application_id: UUID, actor: ActorDep, services: ServicesDep, data: Decision | None = None
) -> SpeakerApplication:
    return await services.speakers.moderate(
        actor,
        application_id,
        SpeakerStatus.REVISION,
        data.comment if data else None,
    )


@router.get("/{application_id}/decisions")
async def own_decisions(
    application_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
) -> list[DecisionRecord]:
    return await services.speakers.decisions(actor, application_id, own=True)


@moderation.get("/{application_id}/decisions")
async def moderation_decisions(
    application_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
) -> list[DecisionRecord]:
    return await services.speakers.decisions(actor, application_id)


@moderation.get("/{application_id}/requirements")
async def requirement_checks(
    application_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
) -> list[RequirementCheck]:
    return await services.speakers.checks(actor, application_id)


@moderation.put("/{application_id}/requirements/{requirement_id}")
async def decide_requirement(
    application_id: UUID,
    requirement_id: UUID,
    data: RequirementCheckInput,
    actor: ActorDep,
    services: ServicesDep,
) -> RequirementCheck:
    return await services.speakers.decide_check(actor, application_id, requirement_id, data.passed)


@program.put("/presentations/{presentation_id}/schedule")
async def schedule(
    presentation_id: UUID,
    data: PresentationScheduleInput,
    actor: ActorDep,
    services: ServicesDep,
) -> Presentation:
    return await services.speakers.schedule(
        actor,
        presentation_id,
        data.room_id,
        data.starts_at,
        data.ends_at,
        data.speaker_ids,
    )


@program.get("/conferences/{conference_id}/presentations")
async def presentations(
    conference_id: UUID,
    services: ServicesDep,
    starts_from: UtcDatetime | None = None,
    starts_before: UtcDatetime | None = None,
    limit: Limit = 20,
    offset: Offset = 0,
    newest: bool = False,
) -> list[ProgramEntry]:
    return [
        ProgramEntry(
            id=talk.id,
            title=talk.details.title,
            abstract=talk.details.abstract,
            room_id=talk.room_id,
            starts_at=talk.starts_at,
            ends_at=talk.ends_at,
            speaker_ids=talk.speaker_ids,
        )
        for talk in await services.speakers.scheduled(
            conference_id, starts_from, starts_before, limit, offset, newest
        )
    ]
