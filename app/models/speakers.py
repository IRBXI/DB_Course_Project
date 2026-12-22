from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class SpeakerStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    REVISION = "revision"


@dataclass(frozen=True)
class PresentationDetails:
    title: str
    abstract: str
    materials_url: str | None = None
    content: str | None = None


@dataclass(frozen=True)
class SpeakerApplication:
    id: UUID
    conference_id: UUID
    speaker_id: UUID
    status: SpeakerStatus
    presentation: PresentationDetails
    registration_id: UUID
    moderation_comment: str | None = None
    topic: str | None = None
    created_at: datetime | None = None
    presentation_id: UUID | None = None


@dataclass(frozen=True)
class Presentation:
    id: UUID
    application_id: UUID
    conference_id: UUID
    details: PresentationDetails
    room_id: UUID | None
    starts_at: datetime | None
    ends_at: datetime | None
    speaker_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class RequirementCheck:
    requirement_id: UUID
    passed: bool | None = None
