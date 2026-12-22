from datetime import date, datetime
from uuid import UUID, uuid5

from app.models.conferences import (
    Conference,
    ConferenceRequest,
    ConferenceStatus,
    DecisionRecord,
    OptionTerms,
    ParticipationMode,
    RegistrationOption,
    RequestDetails,
    RequestStatus,
    Room,
    SpeakerRequirement,
    Venue,
)
from app.repositories.postgres.connection import Connection


class PostgresLocationRepository:
    def __init__(self, connection: Connection):
        self.connection = connection

    async def get(self, venue_id: UUID) -> Venue | None:
        row = await (
            await self.connection.execute(
                """SELECT v.id, v.name, c.name AS city, v.capacity, v.street, v.house, v.city_id
               FROM venues v JOIN cities c ON c.id = v.city_id WHERE v.id = %s""",
                (venue_id,),
            )
        ).fetchone()
        return Venue(**row) if row else None

    async def find(self, city_id: UUID | None, capacity: int, limit: int, offset: int) -> list[Venue]:
        rows = await (
            await self.connection.execute(
                """SELECT v.id, v.name, c.name AS city, v.capacity, v.street, v.house, v.city_id
               FROM venues v JOIN cities c ON c.id = v.city_id
               WHERE v.capacity >= %s AND (%s::uuid IS NULL OR v.city_id = %s)
               ORDER BY v.name, v.id LIMIT %s OFFSET %s""",
                (capacity, city_id, city_id, limit, offset),
            )
        ).fetchall()
        return [Venue(**row) for row in rows]

    async def matching_cities(
        self, city_id: UUID | None, name: str | None
    ) -> list[tuple[UUID, str]]:
        cursor = await self.connection.execute(
            """SELECT id, name FROM cities
               WHERE (%s::uuid IS NULL OR id = %s)
                 AND (%s::text IS NULL OR lower(name) = lower(%s))
               ORDER BY id LIMIT 2""",
            (city_id, city_id, name, name),
        )
        return [(row["id"], row["name"]) for row in await cursor.fetchall()]

    async def rooms(self, venue_id: UUID) -> list[Room]:
        cursor = await self.connection.execute(
            "SELECT id, venue_id, name, capacity FROM rooms WHERE venue_id = %s ORDER BY name, id",
            (venue_id,),
        )
        return [Room(**row) for row in await cursor.fetchall()]


class PostgresConferenceManagementRepository:
    def __init__(self, connection: Connection):
        self.connection = connection

    _request_columns = """SELECT r.id, r.organizer_id, r.status, r.chair_comment, r.submitted_at,
                                 r.created_at, r.topic, r.starts_at, r.ends_at, r.requirements,
                                 r.min_capacity, r.city_id, ci.name AS city, r.venue_id,
                                 r.supporting_document
                          FROM conference_requests r LEFT JOIN cities ci ON ci.id = r.city_id"""
    _conference_columns = """SELECT c.id, c.request_id, r.organizer_id, r.topic,
                                    c.starts_at, c.ends_at, r.venue_id, c.status, c.name
                             FROM conferences c
                             JOIN conference_requests r ON r.id = c.request_id"""

    async def get_request(
        self, request_id: UUID, *, lock: bool = False
    ) -> ConferenceRequest | None:
        query = self._request_columns + " WHERE r.id = %s AND r.archived_at IS NULL"
        if lock:
            query += " FOR UPDATE OF r"
        row = await (await self.connection.execute(query, (request_id,))).fetchone()
        return self._map_request(row) if row is not None else None

    @staticmethod
    def _map_request(row: dict) -> ConferenceRequest:
        request_id = row.pop("id")
        organizer_id = row.pop("organizer_id")
        status = RequestStatus(row.pop("status"))
        chair_comment = row.pop("chair_comment")
        submitted_at = row.pop("submitted_at")
        created_at = row.pop("created_at")
        return ConferenceRequest(
            request_id,
            organizer_id,
            status,
            RequestDetails(**row),
            chair_comment,
            submitted_at,
            created_at,
        )

    async def list_requests(
        self,
        organizer_id: UUID | None,
        status: RequestStatus | None,
        limit: int,
        offset: int,
        newest: bool,
    ) -> list[ConferenceRequest]:
        order = "r.created_at DESC NULLS LAST, r.id DESC" if newest else "r.created_at, r.id"
        cursor = await self.connection.execute(
            self._request_columns + " WHERE r.archived_at IS NULL"
            " AND (%s::uuid IS NULL OR r.organizer_id = %s)"
            " AND (%s::conference_request_status IS NULL OR r.status = %s::conference_request_status)"
            " ORDER BY " + order + " LIMIT %s OFFSET %s",
            (organizer_id, organizer_id, status, status, limit, offset),
        )
        return [self._map_request(row) for row in await cursor.fetchall()]

    async def archive_request(self, request_id: UUID) -> None:
        await self.connection.execute(
            "UPDATE conference_requests SET archived_at = now() WHERE id = %s",
            (request_id,),
        )

    async def add_request(self, organizer_id: UUID, details: RequestDetails) -> ConferenceRequest:
        status = RequestStatus.DRAFT
        cursor = await self.connection.execute(
            """INSERT INTO conference_requests
               (organizer_id, topic, starts_at, ends_at, requirements, min_capacity,
                city_id, venue_id, status, supporting_document)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id, created_at""",
            (
                organizer_id,
                details.topic,
                details.starts_at,
                details.ends_at,
                details.requirements,
                details.min_capacity,
                details.city_id,
                details.venue_id,
                status,
                details.supporting_document,
            ),
        )
        row = await cursor.fetchone()
        request = ConferenceRequest(
            row["id"], organizer_id, status, details, created_at=row["created_at"]
        )
        await self._request_history(request, organizer_id)
        return request

    async def save_request(self, request: ConferenceRequest, actor_id: UUID) -> None:
        details = request.details
        await self.connection.execute(
            """UPDATE conference_requests
               SET topic = %s, starts_at = %s, ends_at = %s, requirements = %s, min_capacity = %s,
                   city_id = %s, venue_id = %s, status = %s, chair_comment = %s,
                   supporting_document = %s, submitted_at = %s WHERE id = %s""",
            (
                details.topic,
                details.starts_at,
                details.ends_at,
                details.requirements,
                details.min_capacity,
                details.city_id,
                details.venue_id,
                request.status,
                request.chair_comment,
                details.supporting_document,
                request.submitted_at,
                request.id,
            ),
        )
        await self._request_history(request, actor_id)

    async def _request_history(self, request: ConferenceRequest, actor_id: UUID) -> None:
        await self.connection.execute(
            """INSERT INTO conference_request_history (request_id, actor_id, status, chair_comment)
               VALUES (%s, %s, %s, %s)""",
            (request.id, actor_id, request.status, request.chair_comment),
        )

    async def approvals(self, request_id: UUID) -> list[DecisionRecord]:
        # Editing a rejected request also writes history, but leaves its status unchanged.
        cursor = await self.connection.execute(
            """WITH history AS (
                   SELECT id, actor_id, status, chair_comment, recorded_at,
                          lag(status) OVER (ORDER BY id) AS previous_status
                   FROM conference_request_history WHERE request_id = %s
               )
               SELECT id, actor_id AS person_id, status AS decision,
                      chair_comment AS comment, recorded_at AS decided_at
               FROM history
               WHERE status IN ('approved', 'rejected') AND status IS DISTINCT FROM previous_status
               ORDER BY id DESC""",
            (request_id,),
        )
        # The API exposes UUIDs while the history table uses a bigint identity.
        return [
            DecisionRecord(**{**row, "id": uuid5(request_id, str(row["id"]))})
            for row in await cursor.fetchall()
        ]

    async def add_conference(
        self,
        request: ConferenceRequest,
        venue_id: UUID,
        name: str,
        starts_at: datetime,
        ends_at: datetime,
    ) -> Conference | None:
        details = request.details
        status = ConferenceStatus.PUBLISHED
        cursor = await self.connection.execute(
            """INSERT INTO conferences
               (request_id, status, name, starts_at, ends_at)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (request_id) DO NOTHING RETURNING id""",
            (
                request.id,
                status,
                name,
                starts_at,
                ends_at,
            ),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        conference_id = row["id"]
        await self._conference_history(conference_id, status, request.organizer_id, None)
        return Conference(
            conference_id,
            request.id,
            request.organizer_id,
            details.topic,
            starts_at,
            ends_at,
            venue_id,
            status,
            name,
        )

    async def get_conference(self, conference_id: UUID, *, lock: bool = False) -> Conference | None:
        query = self._conference_columns + " WHERE c.id = %s"
        if lock:
            query += " FOR UPDATE OF c"
        row = await (await self.connection.execute(query, (conference_id,))).fetchone()
        return self._map_conference(row) if row else None

    async def published(
        self,
        limit: int,
        offset: int,
        city: str | None,
        starts_from: date | None,
        starts_before: date | None,
        newest: bool,
    ) -> list[Conference]:
        order = "c.starts_at DESC, c.id DESC" if newest else "c.starts_at, c.id"
        cursor = await self.connection.execute(
            self._conference_columns
            + """ JOIN venues v ON v.id = r.venue_id
               JOIN cities ci ON ci.id = v.city_id WHERE c.status = 'published'
               AND (%s::text IS NULL OR lower(ci.name) = lower(%s))
               AND (%s::date IS NULL OR c.starts_at >= (%s::date::timestamp AT TIME ZONE 'UTC'))
               AND (%s::date IS NULL OR c.starts_at < (%s::date::timestamp AT TIME ZONE 'UTC')) ORDER BY """
            + order
            + " LIMIT %s OFFSET %s",
            (city, city, starts_from, starts_from, starts_before, starts_before, limit, offset),
        )
        return [self._map_conference(row) for row in await cursor.fetchall()]

    @staticmethod
    def _map_conference(row: dict) -> Conference:
        row["status"] = ConferenceStatus(row["status"])
        return Conference(**row)

    async def save_schedule(self, conference: Conference) -> None:
        await self.connection.execute(
            "UPDATE conferences SET name = %s, starts_at = %s, ends_at = %s WHERE id = %s",
            (conference.name, conference.starts_at, conference.ends_at, conference.id),
        )

    async def set_status(
        self, conference_id: UUID, status: ConferenceStatus, actor_id: UUID, comment: str | None
    ) -> None:
        await self.connection.execute(
            "UPDATE conferences SET status = %s WHERE id = %s", (status, conference_id)
        )
        await self._conference_history(conference_id, status, actor_id, comment)

    async def _conference_history(
        self, conference_id: UUID, status: ConferenceStatus, actor_id: UUID, comment: str | None
    ) -> None:
        await self.connection.execute(
            """INSERT INTO conference_history (conference_id, actor_id, status, comment)
               VALUES (%s, %s, %s, %s)""",
            (conference_id, actor_id, status, comment),
        )


class PostgresConferenceConditionsRepository:
    def __init__(self, connection: Connection):
        self.connection = connection

    @staticmethod
    def _map_option(row: dict) -> RegistrationOption:
        return RegistrationOption(
            row["id"],
            row["conference_id"],
            OptionTerms(
                ParticipationMode(row["mode"]), row["amount_minor"], row["currency"], row["name"]
            ),
        )

    async def options(self, conference_id: UUID) -> list[RegistrationOption]:
        rows = await (
            await self.connection.execute(
                "SELECT * FROM registration_options WHERE conference_id = %s ORDER BY mode::text, name, id",
                (conference_id,),
            )
        ).fetchall()
        return [self._map_option(row) for row in rows]

    async def option(self, option_id: UUID) -> RegistrationOption | None:
        row = await (
            await self.connection.execute(
                "SELECT * FROM registration_options WHERE id = %s", (option_id,)
            )
        ).fetchone()
        return self._map_option(row) if row else None

    async def put_option(
        self, conference_id: UUID, terms: OptionTerms, option_id: UUID | None
    ) -> None:
        if option_id is None:
            await self.connection.execute(
                """INSERT INTO registration_options (conference_id, mode, amount_minor, currency, name)
                   VALUES (%s, %s, %s, %s, %s)""",
                (
                    conference_id,
                    terms.mode,
                    terms.amount_minor,
                    terms.currency,
                    terms.name or terms.mode,
                ),
            )
        else:
            await self.connection.execute(
                """UPDATE registration_options SET amount_minor = %s, currency = %s,
                   name = coalesce(%s, name) WHERE id = %s AND conference_id = %s""",
                (terms.amount_minor, terms.currency, terms.name, option_id, conference_id),
            )

    async def requirements(self, conference_id: UUID) -> list[SpeakerRequirement]:
        cursor = await self.connection.execute(
            """SELECT id, description, criterion, materials_required FROM speaker_requirements
               WHERE conference_id = %s ORDER BY criterion, id""",
            (conference_id,),
        )
        return [SpeakerRequirement(**row) for row in await cursor.fetchall()]

    async def put_requirement(self, conference_id: UUID, rule: SpeakerRequirement) -> bool:
        if rule.id is None:
            await self.connection.execute(
                """INSERT INTO speaker_requirements (conference_id, description, criterion, materials_required)
                   VALUES (%s, %s, %s, %s)""",
                (conference_id, rule.description, rule.criterion, rule.materials_required),
            )
            return True
        cursor = await self.connection.execute(
            """UPDATE speaker_requirements SET description = %s, criterion = %s, materials_required = %s
               WHERE conference_id = %s AND id = %s""",
            (rule.description, rule.criterion, rule.materials_required, conference_id, rule.id),
        )
        return cursor.rowcount == 1

    async def delete_option(self, conference_id: UUID, option_id: UUID) -> bool:
        cursor = await self.connection.execute(
            "DELETE FROM registration_options WHERE conference_id = %s AND id = %s",
            (conference_id, option_id),
        )
        return cursor.rowcount == 1

    async def delete_requirement(self, conference_id: UUID, requirement_id: UUID) -> bool:
        cursor = await self.connection.execute(
            "DELETE FROM speaker_requirements WHERE conference_id = %s AND id = %s",
            (conference_id, requirement_id),
        )
        return cursor.rowcount == 1
