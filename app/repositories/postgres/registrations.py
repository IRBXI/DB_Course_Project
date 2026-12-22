from uuid import UUID

from app.models.conferences import ParticipationMode
from app.models.registrations import (
    Payment,
    PaymentStatus,
    Registration,
    RegistrationStatus,
)
from app.repositories.postgres.connection import Connection


class PostgresAttendeeRegistrationRepository:
    def __init__(self, connection: Connection):
        self.connection = connection

    @staticmethod
    def _map_registration(row: dict) -> Registration:
        row["mode"] = ParticipationMode(row["mode"])
        row["status"] = RegistrationStatus(row["status"])
        return Registration(**row)

    @staticmethod
    def _map_payment(row: dict) -> Payment:
        row["status"] = PaymentStatus(row["status"])
        return Payment(**row)

    async def register(
        self, person_id: UUID, conference_id: UUID, option_id: UUID, note: str
    ) -> Registration:
        cursor = await self.connection.execute(
            "SELECT * FROM register_participant(%s, %s, %s, %s)",
            (person_id, conference_id, option_id, note),
        )
        return self._map_registration(await cursor.fetchone())

    async def cancel(self, person_id: UUID, registration_id: UUID) -> Registration:
        cursor = await self.connection.execute(
            "SELECT * FROM cancel_participation(%s, %s)",
            (person_id, registration_id),
        )
        return self._map_registration(await cursor.fetchone())

    async def get(self, registration_id: UUID) -> Registration | None:
        query = "SELECT * FROM v_registration_details WHERE id = %s"
        cursor = await self.connection.execute(query, (registration_id,))
        row = await cursor.fetchone()
        return self._map_registration(row) if row else None

    async def find(self, person_id: UUID, conference_id: UUID) -> Registration | None:
        query = "SELECT * FROM v_registration_details WHERE person_id = %s AND conference_id = %s"
        cursor = await self.connection.execute(query, (person_id, conference_id))
        row = await cursor.fetchone()
        return self._map_registration(row) if row else None

    async def for_person(
        self,
        person_id: UUID,
        limit: int,
        offset: int,
        status: RegistrationStatus | None = None,
        conference_id: UUID | None = None,
        newest: bool = True,
    ) -> list[Registration]:
        order = "registered_at DESC NULLS LAST, id DESC" if newest else "registered_at, id"
        cursor = await self.connection.execute(
            "SELECT * FROM v_registration_details WHERE person_id = %s"
            " AND (%s::registration_status IS NULL OR status = %s::registration_status)"
            " AND (%s::uuid IS NULL OR conference_id = %s) ORDER BY "
            + order
            + " LIMIT %s OFFSET %s",
            (person_id, status, status, conference_id, conference_id, limit, offset),
        )
        return [self._map_registration(row) for row in await cursor.fetchall()]

    async def payment(self, registration_id: UUID) -> Payment | None:
        cursor = await self.connection.execute(
            "SELECT * FROM payments WHERE registration_id = %s", (registration_id,)
        )
        row = await cursor.fetchone()
        return self._map_payment(row) if row else None

    async def pay(self, registration_id: UUID, actor_id: UUID) -> Payment:
        cursor = await self.connection.execute(
            "SELECT * FROM pay_registration(%s, %s)", (registration_id, actor_id)
        )
        return self._map_payment(await cursor.fetchone())

    async def confirm_payment(self, registration_id: UUID, actor_id: UUID) -> Payment:
        cursor = await self.connection.execute(
            "SELECT * FROM confirm_payment(%s, %s)", (registration_id, actor_id)
        )
        return self._map_payment(await cursor.fetchone())
