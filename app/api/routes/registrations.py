from uuid import UUID

from fastapi import APIRouter

from app.api.dependencies import ActorDep, Limit, Offset, ServicesDep
from app.api.schemas import RegistrationInput
from app.models.registrations import Payment, Registration, RegistrationStatus

router = APIRouter(tags=["registrations"])


@router.post("/registrations", status_code=201)
async def register(data: RegistrationInput, actor: ActorDep, services: ServicesDep) -> Registration:
    return await services.registrations.register(
        actor, data.conference_id, data.option_id, data.note
    )


@router.get("/registrations/{registration_id}")
async def registration(
    registration_id: UUID, actor: ActorDep, services: ServicesDep
) -> Registration:
    return await services.registrations.get(actor, registration_id)


@router.get("/persons/{person_id}/registrations")
async def registrations(
    person_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
    limit: Limit = 20,
    offset: Offset = 0,
    status: RegistrationStatus | None = None,
    conference_id: UUID | None = None,
    newest: bool = True,
) -> list[Registration]:
    return await services.registrations.for_person(
        actor, person_id, limit, offset, status, conference_id, newest
    )


@router.get("/registrations/{registration_id}/status")
async def status(
    registration_id: UUID, actor: ActorDep, services: ServicesDep
) -> dict[str, RegistrationStatus]:
    item = await services.registrations.get(actor, registration_id)
    return {"status": item.status}


@router.get("/registrations/{registration_id}/payment")
async def payment(registration_id: UUID, actor: ActorDep, services: ServicesDep) -> Payment:
    return await services.registrations.payment(actor, registration_id)


@router.delete("/registrations/{registration_id}")
async def cancel_registration(
    registration_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
) -> Registration:
    return await services.registrations.cancel(actor, registration_id)


@router.post("/registrations/{registration_id}/pay", tags=["payments"])
async def pay(registration_id: UUID, actor: ActorDep, services: ServicesDep) -> Payment:
    """Учебная оплата своей регистрации без списания денег. Повтор безопасен."""
    return await services.registrations.pay(actor, registration_id)


@router.post("/payments/{registration_id}/confirm", tags=["payments"])
async def confirm_payment(registration_id: UUID, actor: ActorDep, services: ServicesDep) -> Payment:
    """Record a manual payment as an active organizer of this conference."""
    return await services.registrations.confirm_payment(actor, registration_id)
