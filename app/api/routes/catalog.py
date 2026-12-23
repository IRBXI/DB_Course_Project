from uuid import UUID

from fastapi import APIRouter

from app.api.dependencies import ActorDep, Limit, Offset, ServicesDep
from app.api.schemas import Capacity, Input, ShortText
from app.models.catalog import CatalogVenue, VenueDetails
from app.models.conferences import Room

router = APIRouter(prefix="/catalog", tags=["catalog"])


class VenueInput(Input):
    city_id: UUID
    name: ShortText
    capacity: Capacity
    street: ShortText | None = None
    house: ShortText | None = None


class RoomInput(Input):
    name: ShortText
    capacity: Capacity


@router.get("/cities")
async def cities(
    actor: ActorDep,
    services: ServicesDep,
    query: ShortText | None = None,
    limit: Limit = 20,
    offset: Offset = 0,
) -> list[dict]:
    return await services.catalog.cities(actor, query, limit, offset)


@router.get("/venues")
async def venues(
    actor: ActorDep,
    services: ServicesDep,
    city_id: UUID | None = None,
    query: ShortText | None = None,
    limit: Limit = 20,
    offset: Offset = 0,
) -> list[CatalogVenue]:
    return await services.catalog.venues(actor, city_id, query, limit, offset)


@router.post("/venues", status_code=201)
async def add_venue(data: VenueInput, actor: ActorDep, services: ServicesDep) -> CatalogVenue:
    return await services.catalog.save_venue(actor, None, VenueDetails(**data.model_dump()))


@router.get("/venues/{venue_id}")
async def venue(venue_id: UUID, actor: ActorDep, services: ServicesDep) -> CatalogVenue:
    return await services.catalog.venue(actor, venue_id)


@router.put("/venues/{venue_id}")
async def update_venue(
    venue_id: UUID,
    data: VenueInput,
    actor: ActorDep,
    services: ServicesDep,
) -> CatalogVenue:
    return await services.catalog.save_venue(actor, venue_id, VenueDetails(**data.model_dump()))


@router.delete("/venues/{venue_id}", status_code=204)
async def delete_venue(venue_id: UUID, actor: ActorDep, services: ServicesDep) -> None:
    await services.catalog.delete_venue(actor, venue_id)


@router.get("/venues/{venue_id}/rooms")
async def rooms(
    venue_id: UUID,
    actor: ActorDep,
    services: ServicesDep,
    limit: Limit = 20,
    offset: Offset = 0,
) -> list[Room]:
    return await services.catalog.rooms(actor, venue_id, limit, offset)


@router.post("/venues/{venue_id}/rooms", status_code=201)
async def add_room(venue_id: UUID, data: RoomInput, actor: ActorDep, services: ServicesDep) -> Room:
    return await services.catalog.save_room(actor, venue_id, None, data.name, data.capacity)


@router.get("/venues/{venue_id}/rooms/{room_id}")
async def room(venue_id: UUID, room_id: UUID, actor: ActorDep, services: ServicesDep) -> Room:
    return await services.catalog.room(actor, venue_id, room_id)


@router.put("/venues/{venue_id}/rooms/{room_id}")
async def update_room(
    venue_id: UUID,
    room_id: UUID,
    data: RoomInput,
    actor: ActorDep,
    services: ServicesDep,
) -> Room:
    return await services.catalog.save_room(actor, venue_id, room_id, data.name, data.capacity)


@router.delete("/venues/{venue_id}/rooms/{room_id}", status_code=204)
async def delete_room(
    venue_id: UUID, room_id: UUID, actor: ActorDep, services: ServicesDep
) -> None:
    await services.catalog.delete_room(actor, venue_id, room_id)
