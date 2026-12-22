from datetime import UTC, date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    model_validator,
)

from app.models.access import AssignmentStatus, PersonSex
from app.models.conferences import ParticipationMode

ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=250, pattern=r"^[^\x00]+$"),
]
LongText = Annotated[str, StringConstraints(max_length=4000, pattern=r"^[^\x00]*$")]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Amount = Annotated[int, Field(ge=0, le=10**14)]
Capacity = Annotated[int, Field(ge=1, le=1_000_000)]


def as_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(as_utc)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AccountInput(Input):
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            max_length=254,
            pattern=r"^[^@\s\x00]+@[^@\s.\x00]+(\.[^@\s.\x00]+)+$",
        ),
    ]
    display_name: ShortText
    password: Annotated[str, Field(min_length=12, max_length=1024, repr=False)]


class LoginInput(Input):
    email: Annotated[str, Field(min_length=3, max_length=254, pattern=r"^[^\x00]+$")]
    password: Annotated[str, Field(min_length=1, max_length=1024, repr=False)]


class SessionOutput(BaseModel):
    access_token: str
    expires_at: datetime
    token_type: Literal["bearer"] = "bearer"


class RequestInput(Input):
    topic: ShortText
    starts_at: UtcDatetime
    ends_at: UtcDatetime
    requirements: LongText = ""
    min_capacity: Capacity = 1
    city: ShortText | None = None
    city_id: UUID | None = None
    venue_id: UUID | None = None
    supporting_document: ShortText | None = None


class RequestPatch(Input):
    topic: ShortText | None = None
    starts_at: UtcDatetime | None = None
    ends_at: UtcDatetime | None = None
    requirements: LongText | None = None
    min_capacity: Capacity | None = None
    city: ShortText | None = None
    city_id: UUID | None = None
    venue_id: UUID | None = None
    supporting_document: ShortText | None = None

    @model_validator(mode="after")
    def check_nulls(self) -> Self:
        required_values = {"topic", "starts_at", "ends_at", "requirements", "min_capacity"}
        for field in required_values & self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class Decision(Input):
    comment: LongText | None = None


class OptionInput(Input):
    id: UUID | None = None
    mode: ParticipationMode
    amount_minor: Amount = 0
    currency: Currency = "RUB"
    name: ShortText | None = None


class SpeakerRequirementInput(Input):
    id: UUID | None = None
    description: LongText = ""
    criterion: ShortText = "review"
    materials_required: bool = False


class ConferenceScheduleInput(Input):
    name: ShortText | None = None
    starts_at: UtcDatetime | None = None
    ends_at: UtcDatetime | None = None

    def schedule_fields(self) -> dict[str, object]:
        return self.model_dump(
            include={"name", "starts_at", "ends_at"},
            exclude_unset=True,
        )


class ConferenceInput(ConferenceScheduleInput):
    request_id: UUID
    registration_options: list[OptionInput] = Field(min_length=1, max_length=100)
    speaker_requirements: list[SpeakerRequirementInput] | SpeakerRequirementInput = Field(
        default_factory=list,
    )


class ConditionsPatch(ConferenceScheduleInput):
    registration_options: list[OptionInput] = Field(default_factory=list, max_length=100)
    speaker_requirements: list[SpeakerRequirementInput] | SpeakerRequirementInput = Field(
        default_factory=list,
    )


class AssignmentInput(Input):
    status: AssignmentStatus


class PersonPatch(Input):
    first_name: ShortText | None = None
    last_name: ShortText | None = None
    middle_name: ShortText | None = None
    phone: ShortText | None = None
    sex: PersonSex = "not stated"
    birth_date: date | None = None


class RegistrationInput(Input):
    conference_id: UUID
    option_id: UUID
    note: LongText = ""


class SpeakerInput(Input):
    conference_id: UUID
    title: ShortText
    abstract: LongText
    materials_url: HttpUrl | None = None
    content: LongText | None = None
    topic: ShortText | None = None
    registration_id: UUID | None = None


class SpeakerPatch(Input):
    title: ShortText | None = None
    abstract: LongText | None = None
    materials_url: HttpUrl | None = None
    content: LongText | None = None
    topic: ShortText | None = None

    @model_validator(mode="after")
    def check_nulls(self) -> Self:
        for field in {"title", "abstract"} & self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class RequirementCheckInput(Input):
    passed: bool


class PresentationScheduleInput(Input):
    room_id: UUID
    starts_at: UtcDatetime
    ends_at: UtcDatetime
    speaker_ids: list[UUID] = Field(default_factory=list, max_length=50)


class ErrorDetails(BaseModel):
    code: str
    message: str


class ErrorOutput(BaseModel):
    error: ErrorDetails


class ProgramEntry(BaseModel):
    id: UUID
    title: str
    abstract: str
    room_id: UUID | None
    starts_at: datetime | None
    ends_at: datetime | None
    speaker_ids: tuple[UUID, ...]
