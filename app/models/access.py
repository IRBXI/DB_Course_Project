from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID


class Role(StrEnum):
    CHAIR = "chair"
    ORGANIZER = "organizer"
    ATTENDEE = "attendee"
    SPEAKER = "speaker"
    CATALOG_ADMIN = "catalog_admin"


@dataclass(frozen=True)
class Actor:
    id: UUID
    roles: frozenset[Role]


@dataclass(frozen=True)
class Credentials:
    person_id: UUID
    password_hash: str


class AssignmentStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"


@dataclass(frozen=True)
class RoleAssignment:
    person_id: UUID
    role: Role
    conference_id: UUID
    assigned_at: datetime
    status: AssignmentStatus


PersonSex = Literal["male", "female", "not stated"]


@dataclass(frozen=True)
class PersonProfile:
    id: UUID
    email: str
    display_name: str
    first_name: str | None
    last_name: str | None
    middle_name: str | None
    phone: str | None
    sex: PersonSex
    birth_date: date | None
