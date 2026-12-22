from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from typing import TYPE_CHECKING
from uuid import UUID

from app.models.access import Actor, AssignmentStatus, PersonProfile, Role, RoleAssignment
from app.models.errors import Forbidden, InvalidInput, NotFound, Unauthenticated

if TYPE_CHECKING:
    from app.repositories.postgres.access import PostgresPersonRoleRepository
    from app.integrations.security import Argon2PasswordHasher


class AuthenticationService:
    def __init__(
        self, repository: PostgresPersonRoleRepository, hasher: Argon2PasswordHasher, ttl: timedelta
    ) -> None:
        self.repository = repository
        self.hasher = hasher
        self.ttl = ttl

    @staticmethod
    def _digest(token: str) -> str:
        return sha256(token.encode()).hexdigest()

    async def register(self, email: str, display_name: str, password: str) -> Actor:
        password_hash = await self.hasher.hash(password)
        person_id = await self.repository.create_attendee(
            email.strip().lower(), display_name, password_hash
        )
        return Actor(person_id, frozenset({Role.ATTENDEE}))

    async def login(self, email: str, password: str) -> tuple[str, datetime]:
        credentials = await self.repository.credentials(email.strip().lower())
        verified = await self.hasher.verify(
            password, credentials.password_hash if credentials else None
        )
        if credentials is None or not verified:
            raise Unauthenticated("Invalid credentials.")
        token = token_urlsafe(32)
        expires_at = datetime.now(UTC) + self.ttl
        await self.repository.save_session(credentials.person_id, self._digest(token), expires_at)
        return token, expires_at

    async def authenticate(self, token: str) -> Actor:
        actor = await self.repository.session_actor(self._digest(token))
        if actor is None:
            raise Unauthenticated("The session is invalid or has expired.")
        return actor

    async def logout(self, token: str) -> None:
        await self.repository.revoke_session(self._digest(token))


class AuthorizationService:
    @staticmethod
    def require_role(actor: Actor, role: Role) -> None:
        if role not in actor.roles:
            raise Forbidden("The operation is unavailable for this role.")

    @staticmethod
    def require_owner(actor: Actor, owner_id: UUID) -> None:
        if actor.id != owner_id:
            raise Forbidden("The resource belongs to another user.")

    def __init__(self, repository: PostgresPersonRoleRepository):
        self.repository = repository

    async def require_assignment(self, actor: Actor, role: Role, conference_id: UUID) -> None:
        if not await self.repository.has_assignment(actor.id, role, conference_id):
            raise Forbidden("An active role assignment for this conference is required.")

    async def enroll(self, actor: Actor, role: Role, conference_id: UUID) -> None:
        await self.repository.enroll(actor.id, role, conference_id)
        await self.require_assignment(actor, role, conference_id)

    async def profile(self, actor: Actor, *, lock: bool = False) -> PersonProfile:
        profile = await self.repository.profile(actor.id, lock=lock)
        if profile is None:
            raise NotFound("Person not found.")
        return profile

    async def edit_profile(self, actor: Actor, changes: dict[str, object]) -> PersonProfile:
        profile = replace(await self.profile(actor, lock=True), **changes)
        if profile.birth_date is not None and profile.birth_date > datetime.now(UTC).date():
            raise InvalidInput("Birth date must not be in the future.")
        await self.repository.save_profile(profile)
        return profile

    async def is_assigned(self, person_id: UUID, role: Role, conference_id: UUID) -> bool:
        return await self.repository.has_assignment(person_id, role, conference_id)

    async def add_assignment(self, person_id: UUID, role: Role, conference_id: UUID) -> None:
        await self.repository.enroll(person_id, role, conference_id)

    async def assignments(self, conference_id: UUID) -> list[RoleAssignment]:
        return await self.repository.assignments(conference_id)

    async def set_assignment(
        self,
        person_id: UUID,
        role: Role,
        conference_id: UUID,
        status: AssignmentStatus,
    ) -> RoleAssignment:
        await self.require_people((person_id,))
        return await self.repository.set_assignment(person_id, role, conference_id, status)

    async def require_people(self, person_ids: tuple[UUID, ...]) -> None:
        if not await self.repository.people_exist(person_ids):
            raise NotFound("Person not found.")
