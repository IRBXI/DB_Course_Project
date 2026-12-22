from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.models.conferences import ParticipationMode


class RegistrationStatus(StrEnum):
    CONFIRMED = "confirmed"
    COMPETITIVE_REVIEW = "competitive_review"
    AWAITING_PAYMENT = "awaiting_payment"
    PAYMENT_FAILED = "payment_failed"
    CANCELLED = "cancelled"


class PaymentStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    FAILED = "failed"


@dataclass(frozen=True)
class Registration:
    id: UUID
    conference_id: UUID
    person_id: UUID
    option_id: UUID
    mode: ParticipationMode
    status: RegistrationStatus
    note: str
    registered_at: datetime | None = None


@dataclass(frozen=True)
class Payment:
    id: UUID
    registration_id: UUID
    amount_minor: int
    currency: str
    status: PaymentStatus
    confirmed_at: datetime | None = None
