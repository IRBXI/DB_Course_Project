from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from app.models.access import Actor, Role
from app.models.errors import Conflict, Forbidden, InvalidInput, NotFound
from app.models.registrations import (
    Payment,
    Registration,
    RegistrationStatus,
)
from app.services.access import AuthorizationService as Access

if TYPE_CHECKING:
    from app.repositories.postgres.registrations import PostgresAttendeeRegistrationRepository


class AttendeeRegistrationService:
    def __init__(
        self,
        repository: PostgresAttendeeRegistrationRepository,
        access: Access,
    ):
        self.repository = repository
        self.access = access

    async def register(
        self, actor: Actor, conference_id: UUID, option_id: UUID, note: str
    ) -> Registration:
        if not actor.roles.intersection({Role.ATTENDEE, Role.SPEAKER}):
            for role in (Role.ATTENDEE, Role.SPEAKER):
                if await self.access.is_assigned(actor.id, role, conference_id):
                    break
            else:
                raise Forbidden("The account must be eligible to register.")
        return await self.repository.register(actor.id, conference_id, option_id, note)

    async def cancel(self, actor: Actor, registration_id: UUID) -> Registration:
        await self.get(actor, registration_id)
        return await self.repository.cancel(actor.id, registration_id)

    async def get(self, actor: Actor, registration_id: UUID) -> Registration:
        registration = await self.repository.get(registration_id)
        if registration is None:
            raise NotFound("Registration not found.")
        Access.require_owner(actor, registration.person_id)
        await self.access.require_assignment(actor, Role.ATTENDEE, registration.conference_id)
        return registration

    async def for_person(
        self,
        actor: Actor,
        person_id: UUID,
        limit: int,
        offset: int,
        status: RegistrationStatus | None = None,
        conference_id: UUID | None = None,
        newest: bool = True,
    ) -> list[Registration]:
        Access.require_owner(actor, person_id)
        return await self.repository.for_person(
            person_id, limit, offset, status, conference_id, newest
        )

    async def for_speaker(
        self, actor: Actor, conference_id: UUID, registration_id: UUID | None
    ) -> Registration:
        if registration_id is None:
            registration = await self.repository.find(actor.id, conference_id)
            if registration is None:
                raise Conflict("Register for the conference before creating a speaker application.")
        else:
            registration = await self.repository.get(registration_id)
            if registration is None:
                raise NotFound("Registration not found.")
            Access.require_owner(actor, registration.person_id)
        if registration.status == RegistrationStatus.CANCELLED:
            raise Conflict("The registration has been cancelled.")
        if registration.conference_id != conference_id:
            raise InvalidInput("The registration must belong to this conference.")
        await self.access.require_assignment(actor, Role.ATTENDEE, conference_id)
        return registration

    async def payment(self, actor: Actor, registration_id: UUID) -> Payment:
        await self.get(actor, registration_id)
        payment = await self.repository.payment(registration_id)
        if payment is None:
            raise NotFound("No payment found for this registration.")
        return payment

    async def pay(self, actor: Actor, registration_id: UUID) -> Payment:
        return await self.repository.pay(registration_id, actor.id)

    async def confirm_payment(self, actor: Actor, registration_id: UUID) -> Payment:
        return await self.repository.confirm_payment(registration_id, actor.id)
