from uuid import UUID

from app.models.access import Actor, Role
from app.models.catalog import CatalogVenue, VenueDetails
from app.models.conferences import Room
from app.models.errors import NotFound
from app.repositories.postgres.catalog import PostgresCatalogRepository
from app.services.access import AuthorizationService


class CatalogService:
    def __init__(self, repository: PostgresCatalogRepository):
        self.repository = repository

    @staticmethod
    def authorize(actor: Actor) -> None:
        AuthorizationService.require_role(actor, Role.CATALOG_ADMIN)

    async def cities(self, actor: Actor, query: str | None, limit: int, offset: int) -> list[dict]:
        self.authorize(actor)
        return await self.repository.cities(query, limit, offset)

    async def venues(
        self,
        actor: Actor,
        city_id: UUID | None,
        query: str | None,
        limit: int,
        offset: int,
    ) -> list[CatalogVenue]:
        self.authorize(actor)
        return await self.repository.venues(city_id, query, limit, offset)

    async def venue(self, actor: Actor, venue_id: UUID) -> CatalogVenue:
        self.authorize(actor)
        venue = await self.repository.venue(venue_id)
        if venue is None:
            raise NotFound("Venue not found.")
        return venue

    async def save_venue(
        self, actor: Actor, venue_id: UUID | None, details: VenueDetails
    ) -> CatalogVenue:
        self.authorize(actor)
        venue = await self.repository.save_venue(venue_id, details)
        if venue is None:
            raise NotFound("Venue not found.")
        return venue

    async def delete_venue(self, actor: Actor, venue_id: UUID) -> None:
        self.authorize(actor)
        if not await self.repository.delete_venue(venue_id):
            raise NotFound("Venue not found.")

    async def rooms(self, actor: Actor, venue_id: UUID, limit: int, offset: int) -> list[Room]:
        await self.venue(actor, venue_id)
        return await self.repository.rooms(venue_id, limit, offset)

    async def room(self, actor: Actor, venue_id: UUID, room_id: UUID) -> Room:
        self.authorize(actor)
        room = await self.repository.room(venue_id, room_id)
        if room is None:
            raise NotFound("Room not found.")
        return room

    async def save_room(
        self,
        actor: Actor,
        venue_id: UUID,
        room_id: UUID | None,
        name: str,
        capacity: int,
    ) -> Room:
        await self.venue(actor, venue_id)
        room = await self.repository.save_room(venue_id, room_id, name, capacity)
        if room is None:
            raise NotFound("Room not found.")
        return room

    async def delete_room(self, actor: Actor, venue_id: UUID, room_id: UUID) -> None:
        self.authorize(actor)
        if not await self.repository.delete_room(venue_id, room_id):
            raise NotFound("Room not found.")
