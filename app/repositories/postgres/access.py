from datetime import datetime
from uuid import UUID

from app.models.access import (
    Actor,
    AssignmentStatus,
    Credentials,
    PersonProfile,
    Role,
    RoleAssignment,
)
from app.repositories.postgres.connection import Connection


class PostgresPersonRoleRepository:
    def __init__(self, connection: Connection):
        self.connection = connection

    async def create_attendee(self, email: str, display_name: str, password_hash: str) -> UUID:
        cursor = await self.connection.execute(
            "SELECT create_attendee(%s, %s, %s) AS id", (email, display_name, password_hash)
        )
        return (await cursor.fetchone())["id"]

    async def credentials(self, email: str) -> Credentials | None:
        row = await (
            await self.connection.execute(
                "SELECT id AS person_id, password_hash FROM persons WHERE email = %s", (email,)
            )
        ).fetchone()
        return Credentials(**row) if row else None

    async def save_session(self, person_id: UUID, digest: str, expires_at: datetime) -> None:
        await self.connection.execute(
            "INSERT INTO sessions (person_id, digest, expires_at) VALUES (%s, %s, %s)",
            (person_id, digest, expires_at),
        )

    async def session_actor(self, digest: str) -> Actor | None:
        row = await (
            await self.connection.execute(
                """SELECT s.person_id,
                      coalesce(array_agg(pr.role) FILTER (WHERE pr.role IS NOT NULL), '{}') AS roles
               FROM sessions s LEFT JOIN person_roles pr ON pr.person_id = s.person_id
               WHERE s.digest = %s AND s.expires_at > now()
               GROUP BY s.person_id""",
                (digest,),
            )
        ).fetchone()
        return (
            Actor(row["person_id"], frozenset(Role(role) for role in row["roles"])) if row else None
        )

    async def revoke_session(self, digest: str) -> None:
        await self.connection.execute("DELETE FROM sessions WHERE digest = %s", (digest,))

    @staticmethod
    def _assignment(row: dict) -> RoleAssignment:
        return RoleAssignment(
            row["person_id"],
            Role(row["role"]),
            row["conference_id"],
            row["assigned_at"],
            AssignmentStatus(row["status"]),
        )

    async def assignments(self, conference_id: UUID) -> list[RoleAssignment]:
        cursor = await self.connection.execute(
            "SELECT * FROM role_assignments WHERE conference_id = %s ORDER BY role, person_id",
            (conference_id,),
        )
        return [self._assignment(row) for row in await cursor.fetchall()]

    async def has_assignment(self, person_id: UUID, role: Role, conference_id: UUID) -> bool:
        cursor = await self.connection.execute(
            """SELECT 1 FROM role_assignments WHERE person_id = %s AND role = %s
               AND conference_id = %s AND status = 'active'""",
            (person_id, role, conference_id),
        )
        return await cursor.fetchone() is not None

    async def enroll(self, person_id: UUID, role: Role, conference_id: UUID) -> None:
        await self.connection.execute(
            """INSERT INTO role_assignments (person_id, role, conference_id) VALUES (%s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (person_id, role, conference_id),
        )

    async def set_assignment(
        self, person_id: UUID, role: Role, conference_id: UUID, status: AssignmentStatus
    ) -> RoleAssignment:
        cursor = await self.connection.execute(
            """INSERT INTO role_assignments (person_id, role, conference_id, status)
               VALUES (%s, %s, %s, %s) ON CONFLICT (person_id, role, conference_id)
               DO UPDATE SET status = excluded.status,
                 assigned_at = CASE WHEN role_assignments.status = 'revoked'
                                      AND excluded.status = 'active' THEN now()
                                    ELSE role_assignments.assigned_at END
               RETURNING *""",
            (person_id, role, conference_id, status),
        )
        return self._assignment(await cursor.fetchone())

    async def profile(self, person_id: UUID, *, lock: bool = False) -> PersonProfile | None:
        query = """SELECT id, email, display_name, first_name, last_name, middle_name, phone, sex,
                          birth_date FROM persons WHERE id = %s"""
        if lock:
            query += " FOR UPDATE"
        cursor = await self.connection.execute(query, (person_id,))
        row = await cursor.fetchone()
        return PersonProfile(**row) if row is not None else None

    async def save_profile(self, profile: PersonProfile) -> None:
        await self.connection.execute(
            """UPDATE persons SET first_name = %s, last_name = %s, middle_name = %s,
               phone = %s, sex = %s::person_sex, birth_date = %s WHERE id = %s""",
            (
                profile.first_name,
                profile.last_name,
                profile.middle_name,
                profile.phone,
                profile.sex,
                profile.birth_date,
                profile.id,
            ),
        )

    async def people_exist(self, person_ids: tuple[UUID, ...]) -> bool:
        cursor = await self.connection.execute(
            "SELECT count(*) AS total FROM persons WHERE id = ANY(%s::uuid[])",
            (list(person_ids),),
        )
        return (await cursor.fetchone())["total"] == len(person_ids)
