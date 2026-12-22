from datetime import datetime
from uuid import UUID, uuid5

from app.models.conferences import DecisionRecord
from app.models.speakers import (
    Presentation,
    PresentationDetails,
    RequirementCheck,
    SpeakerApplication,
    SpeakerStatus,
)
from app.repositories.postgres.connection import Connection


class PostgresSpeakerApplicationRepository:
    _select = """SELECT a.id, info.conference_id, info.speaker_id, a.status, a.moderation_comment,
                        a.registration_id, a.topic, a.created_at, p.id AS presentation_id,
                        p.title, p.abstract, p.materials_url, p.content
                 FROM speaker_applications a
                 JOIN v_speaker_application_details info ON info.id = a.id
                 JOIN presentations p ON p.application_id = a.id"""

    def __init__(self, connection: Connection):
        self.connection = connection

    async def add(
        self,
        conference_id: UUID,
        speaker_id: UUID,
        registration_id: UUID,
        topic: str,
        details: PresentationDetails,
    ) -> SpeakerApplication | None:
        status = SpeakerStatus.DRAFT
        cursor = await self.connection.execute(
            """INSERT INTO speaker_applications
               (status, registration_id, topic)
               VALUES (%s, %s, %s)
               ON CONFLICT (registration_id) DO NOTHING RETURNING id, created_at""",
            (status, registration_id, topic),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        application = SpeakerApplication(
            row["id"],
            conference_id,
            speaker_id,
            status,
            details,
            registration_id=registration_id,
            topic=topic,
            created_at=row["created_at"],
        )
        await self._history(application, speaker_id)
        return application

    async def change(self, application: SpeakerApplication) -> None:
        await self.connection.execute(
            "UPDATE speaker_applications SET topic = %s WHERE id = %s",
            (application.topic, application.id),
        )

    @staticmethod
    def _map_application(row: dict) -> SpeakerApplication:
        details = PresentationDetails(
            row.pop("title"), row.pop("abstract"), row.pop("materials_url"), row.pop("content")
        )
        row["status"] = SpeakerStatus(row["status"])
        return SpeakerApplication(presentation=details, **row)

    async def get(self, application_id: UUID, *, lock: bool = False) -> SpeakerApplication | None:
        query = self._select + " WHERE a.id = %s"
        if lock:
            query += " FOR UPDATE OF a, p"
        row = await (await self.connection.execute(query, (application_id,))).fetchone()
        return self._map_application(row) if row else None

    async def for_conference(
        self,
        conference_id: UUID,
        limit: int,
        offset: int,
        status: SpeakerStatus | None,
        newest: bool,
    ) -> list[SpeakerApplication]:
        order = "a.created_at DESC NULLS LAST, a.id DESC" if newest else "a.created_at, a.id"
        cursor = await self.connection.execute(
            self._select + " WHERE info.conference_id = %s AND a.status <> 'draft'"
            " AND (%s::speaker_application_status IS NULL OR a.status = %s::speaker_application_status)"
            " ORDER BY " + order + " LIMIT %s OFFSET %s",
            (conference_id, status, status, limit, offset),
        )
        return [self._map_application(row) for row in await cursor.fetchall()]

    async def set_status(self, application: SpeakerApplication, actor_id: UUID) -> None:
        await self.connection.execute(
            "UPDATE speaker_applications SET status = %s, moderation_comment = %s WHERE id = %s",
            (application.status, application.moderation_comment, application.id),
        )
        await self._history(application, actor_id)

    async def _history(self, application: SpeakerApplication, actor_id: UUID) -> None:
        await self.connection.execute(
            """INSERT INTO speaker_application_history (application_id, actor_id, status, comment)
               VALUES (%s, %s, %s, %s)""",
            (application.id, actor_id, application.status, application.moderation_comment),
        )

    async def replace_checks(
        self, application_id: UUID, requirement_ids: tuple[UUID, ...]
    ) -> None:
        await self.connection.execute(
            "DELETE FROM speaker_application_requirements WHERE application_id = %s",
            (application_id,),
        )
        await self.connection.execute(
            """INSERT INTO speaker_application_requirements (application_id, requirement_id)
               SELECT %s, req FROM unnest(%s::uuid[]) AS req""",
            (application_id, list(requirement_ids)),
        )

    async def checks(self, application_id: UUID) -> list[RequirementCheck]:
        cursor = await self.connection.execute(
            """SELECT requirement_id, passed FROM speaker_application_requirements
               WHERE application_id = %s ORDER BY requirement_id""",
            (application_id,),
        )
        return [RequirementCheck(**row) for row in await cursor.fetchall()]

    async def save_check(self, application_id: UUID, check: RequirementCheck) -> bool:
        cursor = await self.connection.execute(
            """UPDATE speaker_application_requirements SET passed = %s
               WHERE application_id = %s AND requirement_id = %s""",
            (check.passed, application_id, check.requirement_id),
        )
        return cursor.rowcount == 1

    async def decisions(self, application_id: UUID) -> list[DecisionRecord]:
        cursor = await self.connection.execute(
            """SELECT id, person_id, decision, comment, decided_at FROM moderation_decisions
               WHERE application_id = %s ORDER BY decided_at, id""",
            (application_id,),
        )
        return [
            DecisionRecord(**{**row, "id": uuid5(application_id, str(row["id"]))})
            for row in await cursor.fetchall()
        ]


class PostgresPresentationRepository:
    _select = """SELECT p.id, p.application_id, p.conference_id, p.title, p.abstract, p.materials_url,
                        p.content, p.room_id, p.starts_at, p.ends_at,
                        ARRAY(SELECT s.person_id FROM presentation_speakers s
                              WHERE s.presentation_id = p.id ORDER BY s.person_id) AS speaker_ids
                 FROM v_presentation_details p"""

    def __init__(self, connection: Connection):
        self.connection = connection

    async def add(self, application: SpeakerApplication) -> UUID:
        details = application.presentation
        cursor = await self.connection.execute(
            """INSERT INTO presentations (application_id, title, abstract, materials_url, content)
               VALUES (%s, %s, %s, %s, %s) RETURNING id""",
            (
                application.id,
                details.title,
                details.abstract,
                details.materials_url,
                details.content,
            ),
        )
        presentation_id = (await cursor.fetchone())["id"]
        await self._replace_speakers(presentation_id, (application.speaker_id,))
        return presentation_id

    async def save(self, application_id: UUID, details: PresentationDetails) -> None:
        await self.connection.execute(
            """UPDATE presentations SET title = %s, abstract = %s, materials_url = %s, content = %s
               WHERE application_id = %s""",
            (
                details.title,
                details.abstract,
                details.materials_url,
                details.content,
                application_id,
            ),
        )

    @staticmethod
    def _map(row: dict) -> Presentation:
        details = PresentationDetails(
            row.pop("title"),
            row.pop("abstract"),
            row.pop("materials_url"),
            row.pop("content"),
        )
        row["speaker_ids"] = tuple(row["speaker_ids"])
        return Presentation(details=details, **row)

    async def get(self, presentation_id: UUID) -> Presentation | None:
        cursor = await self.connection.execute(
            self._select + " WHERE p.id = %s", (presentation_id,)
        )
        row = await cursor.fetchone()
        return self._map(row) if row else None

    async def list_scheduled(
        self,
        conference_id: UUID,
        starts_from: datetime | None,
        starts_before: datetime | None,
        limit: int,
        offset: int,
        newest: bool,
    ) -> list[Presentation]:
        order = "p.starts_at DESC, p.id DESC" if newest else "p.starts_at, p.id"
        cursor = await self.connection.execute(
            self._select
            + """ JOIN speaker_applications a ON a.id = p.application_id
               WHERE p.conference_id = %s AND a.status = 'accepted' AND p.room_id IS NOT NULL
               AND (%s::timestamptz IS NULL OR p.starts_at >= %s)
               AND (%s::timestamptz IS NULL OR p.starts_at < %s)
               ORDER BY """
            + order
            + " LIMIT %s OFFSET %s",
            (conference_id, starts_from, starts_from, starts_before, starts_before, limit, offset),
        )
        return [self._map(row) for row in await cursor.fetchall()]

    async def schedule(self, presentation: Presentation) -> None:
        await self.connection.execute(
            """UPDATE presentations SET room_id = %s, starts_at = %s, ends_at = %s WHERE id = %s""",
            (presentation.room_id, presentation.starts_at, presentation.ends_at, presentation.id),
        )
        await self._replace_speakers(presentation.id, presentation.speaker_ids)

    async def _replace_speakers(self, presentation_id: UUID, speaker_ids: tuple[UUID, ...]) -> None:
        await self.connection.execute(
            "DELETE FROM presentation_speakers WHERE presentation_id = %s", (presentation_id,)
        )
        await self.connection.execute(
            """INSERT INTO presentation_speakers (presentation_id, person_id)
               SELECT %s, person FROM unnest(%s::uuid[]) AS person""",
            (presentation_id, list(speaker_ids)),
        )
