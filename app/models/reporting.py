from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum


class Report(StrEnum):
    CONFERENCE_OVERVIEW = "conference_overview"
    MODERATION_QUEUE = "moderation_queue"
    PENDING_PAYMENTS = "pending_payments"
    CONFERENCE_PROGRAM = "conference_program"
    SPEAKER_RANKING = "speaker_ranking"
    APPLICATION_CRITERIA_ISSUES = "application_criteria_issues"
    REGISTRATION_FUNNEL = "registration_funnel"
    DAILY_RECEIPTS = "daily_receipts"


@dataclass(frozen=True)
class ReportParameters:
    start: date
    end: date
    as_of: datetime
    waiting_hours: int
    limit: int
    offset: int
