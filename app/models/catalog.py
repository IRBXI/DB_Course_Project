from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class VenueDetails:
    city_id: UUID
    name: str
    capacity: int
    street: str | None = None
    house: str | None = None


@dataclass(frozen=True)
class CatalogVenue(VenueDetails):
    id: UUID | None = None
