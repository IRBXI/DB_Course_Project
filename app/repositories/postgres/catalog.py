from uuid import UUID

from app.models.catalog import CatalogVenue, VenueDetails
from app.models.conferences import Room
from app.repositories.postgres.connection import Connection


class PostgresCatalogRepository:
    def __init__(self, connection: Connection):
        self.connection = connection

    async def cities(self, query: str | None, limit: int, offset: int) -> list[dict]:
        cursor = await self.connection.execute(
            """SELECT city.id, city.name, r.name AS region, country.name AS country FROM cities city
               JOIN regions r ON r.id = city.region_id JOIN countries country ON country.id = r.country_id
               WHERE (%s::text IS NULL OR strpos(lower(city.name), lower(%s)) > 0)
               ORDER BY city.name, city.id LIMIT %s OFFSET %s""",
            (query, query, limit, offset),
        )
        return await cursor.fetchall()

    async def venues(
        self, city_id: UUID | None, query: str | None, limit: int, offset: int
    ) -> list[CatalogVenue]:
        cursor = await self.connection.execute(
            """SELECT * FROM venues WHERE (%s::uuid IS NULL OR city_id = %s)
               AND (%s::text IS NULL OR strpos(lower(name), lower(%s)) > 0)
               ORDER BY name, id LIMIT %s OFFSET %s""",
            (city_id, city_id, query, query, limit, offset),
        )
        return [CatalogVenue(**row) for row in await cursor.fetchall()]

    async def venue(self, venue_id: UUID) -> CatalogVenue | None:
        cursor = await self.connection.execute("SELECT * FROM venues WHERE id = %s", (venue_id,))
        row = await cursor.fetchone()
        return CatalogVenue(**row) if row else None

    async def save_venue(self, venue_id: UUID | None, details: VenueDetails) -> CatalogVenue | None:
        fields = (details.city_id, details.name, details.capacity, details.street, details.house)
        if venue_id is None:
            cursor = await self.connection.execute(
                """INSERT INTO venues (city_id, name, capacity, street, house)
                   VALUES (%s, %s, %s, %s, %s) RETURNING *""",
                fields,
            )
        else:
            cursor = await self.connection.execute(
                """UPDATE venues SET city_id = %s, name = %s, capacity = %s, street = %s,
                   house = %s WHERE id = %s RETURNING *""",
                (*fields, venue_id),
            )
        row = await cursor.fetchone()
        return CatalogVenue(**row) if row else None

    async def delete_venue(self, venue_id: UUID) -> bool:
        cursor = await self.connection.execute("DELETE FROM venues WHERE id = %s", (venue_id,))
        return cursor.rowcount == 1

    async def rooms(self, venue_id: UUID, limit: int, offset: int) -> list[Room]:
        cursor = await self.connection.execute(
            "SELECT * FROM rooms WHERE venue_id = %s ORDER BY name, id LIMIT %s OFFSET %s",
            (venue_id, limit, offset),
        )
        return [Room(**row) for row in await cursor.fetchall()]

    async def room(self, venue_id: UUID, room_id: UUID) -> Room | None:
        cursor = await self.connection.execute(
            "SELECT * FROM rooms WHERE id = %s AND venue_id = %s",
            (room_id, venue_id),
        )
        row = await cursor.fetchone()
        return Room(**row) if row else None

    async def save_room(
        self, venue_id: UUID, room_id: UUID | None, name: str, capacity: int
    ) -> Room | None:
        if room_id is None:
            cursor = await self.connection.execute(
                "INSERT INTO rooms (name, capacity, venue_id) VALUES (%s, %s, %s) RETURNING *",
                (name, capacity, venue_id),
            )
        else:
            cursor = await self.connection.execute(
                "UPDATE rooms SET name = %s, capacity = %s WHERE id = %s AND venue_id = %s RETURNING *",
                (name, capacity, room_id, venue_id),
            )
        row = await cursor.fetchone()
        return Room(**row) if row else None

    async def delete_room(self, venue_id: UUID, room_id: UUID) -> bool:
        cursor = await self.connection.execute(
            "DELETE FROM rooms WHERE id = %s AND venue_id = %s",
            (room_id, venue_id),
        )
        return cursor.rowcount == 1
