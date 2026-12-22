from datetime import date
from uuid import UUID

from fastapi import APIRouter

from app.api.dependencies import ActorDep, Limit, Offset, OptionalActorDep, ServicesDep
from app.api.schemas import (
    AssignmentInput,
    ConditionsPatch,
    ConferenceInput,
    Decision,
    RequestInput,
    RequestPatch,
    ShortText,
    SpeakerRequirementInput,
)
from app.models.access import Role, RoleAssignment
from app.models.conferences import (
    Conference,
    ConferenceRequest,
    DecisionRecord,
    OptionTerms,
    RegistrationOption,
    RequestDetails,
    RequestStatus,
    Room,
    SpeakerRequirement,
    Venue,
)

router = APIRouter(tags=["conferences"])


@router.post("/conference-requests", status_code=201)
async def create_request(
    data: RequestInput, actor: ActorDep, services: ServicesDep
) -> ConferenceRequest:
    return await services.conferences.create_request(actor, RequestDetails(**data.model_dump()))


@router.get("/conference-requests/{request_id}")
async def get_request(
    request_id: UUID, actor: ActorDep, services: ServicesDep
) -> ConferenceRequest:
    return await services.conferences.get_request(actor, request_id)


@router.patch("/conference-requests/{request_id}")
async def update_request(
    request_id: UUID, data: RequestPatch, actor: ActorDep, services: ServicesDep
) -> ConferenceRequest:
    return await services.conferences.change_request(
        actor, request_id, data.model_dump(exclude_unset=True)
    )


@router.get("/conference-requests/{request_id}/venues")
async def venues(
    request_id: UUID, actor: ActorDep, services: ServicesDep, limit: Limit = 20, offset: Offset = 0
) -> list[Venue]:
    return await services.conferences.venues(actor, request_id, limit, offset)


@router.post("/conference-requests/{request_id}/register")
async def register_request(
    request_id: UUID, actor: ActorDep, services: ServicesDep
) -> ConferenceRequest:
    return await services.conferences.submit_request(actor, request_id)


@router.post("/conference-requests/{request_id}/approve")
async def approve_request(
    request_id: UUID, actor: ActorDep, services: ServicesDep, data: Decision | None = None
) -> ConferenceRequest:
    return await services.conferences.decide_request(
        actor, request_id, True, data.comment if data else None
    )


@router.post("/conference-requests/{request_id}/reject")
async def reject_request(
    request_id: UUID, actor: ActorDep, services: ServicesDep, data: Decision | None = None
) -> ConferenceRequest:
    return await services.conferences.decide_request(
        actor, request_id, False, data.comment if data else None
    )


@router.get("/conferences")
async def conferences(
    services: ServicesDep,
    limit: Limit = 20,
    offset: Offset = 0,
    city: ShortText | None = None,
    starts_from: date | None = None,
    starts_before: date | None = None,
    newest: bool = False,
) -> list[Conference]:
    return await services.conferences.published(
        limit, offset, city, starts_from, starts_before, newest
    )


@router.post("/conferences/register", status_code=201)
async def publish(data: ConferenceInput, actor: ActorDep, services: ServicesDep) -> Conference:
    return await services.conferences.publish(
        actor,
        data.request_id,
        [
            (option.id, OptionTerms(**option.model_dump(exclude={"id"})))
            for option in data.registration_options
        ],
        _requirements(data.speaker_requirements),
        data.schedule_fields(),
    )


@router.get("/conferences/{conference_id}")
async def conference(
    conference_id: UUID, actor: OptionalActorDep, services: ServicesDep
) -> Conference:
    return await services.conferences.get(conference_id, actor)


@router.patch("/conferences/{conference_id}")
async def update_conference(
    conference_id: UUID, data: ConditionsPatch, actor: ActorDep, services: ServicesDep
) -> Conference:
    return await services.conferences.update_conditions(
        actor,
        conference_id,
        [
            (option.id, OptionTerms(**option.model_dump(exclude={"id"})))
            for option in data.registration_options
        ],
        _requirements(data.speaker_requirements),
        data.schedule_fields(),
    )


@router.get("/conferences/{conference_id}/registration-options")
async def registration_options(
    conference_id: UUID, services: ServicesDep
) -> list[RegistrationOption]:
    return await services.conferences.options(conference_id)


@router.get("/conferences/{conference_id}/speaker-requirements")
async def speaker_requirements(
    conference_id: UUID, services: ServicesDep
) -> list[SpeakerRequirement]:
    return await services.conferences.speaker_requirements(conference_id)


@router.post("/conferences/{conference_id}/approve")
async def approve_conference(
    conference_id: UUID, actor: ActorDep, services: ServicesDep, data: Decision | None = None
) -> Conference:
    return await services.conferences.transition(
        actor, conference_id, "approve", data.comment if data else None
    )


@router.post("/conferences/{conference_id}/reject")
async def reject_conference(
    conference_id: UUID, actor: ActorDep, services: ServicesDep, data: Decision | None = None
) -> Conference:
    return await services.conferences.transition(
        actor, conference_id, "reject", data.comment if data else None
    )


@router.post("/conferences/{conference_id}/cancel")
async def cancel_conference(
    conference_id: UUID, actor: ActorDep, services: ServicesDep, data: Decision | None = None
) -> Conference:
    return await services.conferences.transition(
        actor, conference_id, "cancel", data.comment if data else None
    )


@router.post("/conferences/{conference_id}/redo")
async def redo_conference(
    conference_id: UUID, actor: ActorDep, services: ServicesDep, data: Decision | None = None
) -> Conference:
    return await services.conferences.transition(
        actor, conference_id, "redo", data.comment if data else None
    )


def _requirements(
    value: list[SpeakerRequirementInput] | SpeakerRequirementInput,
) -> list[SpeakerRequirement]:
    items = value if isinstance(value, list) else [value]
    return [SpeakerRequirement(**item.model_dump()) for item in items]


@router.get("/conference-requests/{request_id}/approvals")
async def request_approvals(
    request_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
) -> list[DecisionRecord]:
    return await services.conferences.approvals(actor, request_id)


@router.get("/conferences/{conference_id}/rooms")
async def conference_rooms(
    conference_id: UUID,
    actor: OptionalActorDep,
    services: ServicesDep,
) -> list[Room]:
    return await services.conferences.rooms(conference_id, actor)


@router.get("/conferences/{conference_id}/role-assignments")
async def role_assignments(
    conference_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
) -> list[RoleAssignment]:
    return await services.conferences.assignments(actor, conference_id)


@router.put("/conferences/{conference_id}/role-assignments/{person_id}/{role}")
async def set_role_assignment(
    conference_id: UUID,
    person_id: UUID,
    role: Role,
    data: AssignmentInput,
    actor: ActorDep,
    services: ServicesDep,
) -> RoleAssignment:
    return await services.conferences.set_assignment(
        actor, conference_id, person_id, role, data.status
    )


@router.get("/conference-requests")
async def conference_requests(
    actor: ActorDep,
    services: ServicesDep,
    status: RequestStatus | None = None,
    limit: Limit = 20,
    offset: Offset = 0,
    newest: bool = True,
) -> list[ConferenceRequest]:
    return await services.conferences.list_requests(actor, status, limit, offset, newest)


@router.delete("/conference-requests/{request_id}", status_code=204)
async def archive_request(request_id: UUID, actor: ActorDep, services: ServicesDep) -> None:
    await services.conferences.archive_request(actor, request_id)


@router.delete("/conferences/{conference_id}")
async def archive_conference(
    conference_id: UUID, actor: ActorDep, services: ServicesDep
) -> Conference:
    return await services.conferences.transition(actor, conference_id, "cancel", None)


@router.delete("/conferences/{conference_id}/registration-options/{option_id}", status_code=204)
async def delete_option(
    conference_id: UUID,
    option_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
) -> None:
    await services.conferences.delete_option(actor, conference_id, option_id)


@router.delete(
    "/conferences/{conference_id}/speaker-requirements/{requirement_id}", status_code=204
)
async def delete_requirement(
    conference_id: UUID,
    requirement_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
) -> None:
    await services.conferences.delete_requirement(actor, conference_id, requirement_id)
