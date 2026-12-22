from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.models.errors import InvalidInput


class RequestStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    REJECTED = "rejected"


class ConferenceStatus(StrEnum):
    PUBLISHED = "published"
    PENDING = "pending"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class ParticipationMode(StrEnum):
    FREE = "free"
    COMPETITIVE = "competitive"
    PAID = "paid"


@dataclass(frozen=True)
class RequestDetails:
    topic: str
    starts_at: datetime
    ends_at: datetime
    requirements: str = ""
    min_capacity: int = 1
    city: str | None = None
    venue_id: UUID | None = None
    supporting_document: str | None = None
    city_id: UUID | None = None

    def __post_init__(self) -> None:
        if not self.topic.strip() or self.ends_at <= self.starts_at or self.min_capacity < 1:
            raise InvalidInput("Check the topic, dates and venue capacity.")


@dataclass(frozen=True)
class ConferenceRequest:
    id: UUID
    organizer_id: UUID
    status: RequestStatus
    details: RequestDetails
    chair_comment: str | None = None
    submitted_at: datetime | None = None
    created_at: datetime | None = None


@dataclass(frozen=True)
class Venue:
    id: UUID
    name: str
    city: str
    capacity: int
    street: str | None = None
    house: str | None = None
    city_id: UUID | None = None


@dataclass(frozen=True)
class SpeakerRequirement:
    description: str
    criterion: str
    materials_required: bool = False
    id: UUID | None = None


@dataclass(frozen=True)
class Room:
    id: UUID
    venue_id: UUID
    name: str
    capacity: int


@dataclass(frozen=True)
class DecisionRecord:
    id: UUID
    person_id: UUID
    decision: str
    comment: str | None
    decided_at: datetime


@dataclass(frozen=True)
class Conference:
    id: UUID
    request_id: UUID
    organizer_id: UUID
    topic: str
    starts_at: datetime
    ends_at: datetime
    venue_id: UUID
    status: ConferenceStatus
    name: str


@dataclass(frozen=True)
class OptionTerms:
    mode: ParticipationMode
    amount_minor: int = 0
    currency: str = "RUB"
    name: str | None = None

    def __post_init__(self) -> None:
        if self.mode == ParticipationMode.PAID and self.amount_minor <= 0:
            raise InvalidInput("A paid option requires a positive amount.")
        if self.mode != ParticipationMode.PAID and self.amount_minor != 0:
            raise InvalidInput("Only a paid option can have a nonzero amount.")


@dataclass(frozen=True)
class RegistrationOption:
    id: UUID
    conference_id: UUID
    terms: OptionTerms
