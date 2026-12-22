from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.encoders import jsonable_encoder
from pydantic import AwareDatetime, BaseModel, JsonValue

from app.api.dependencies import ActorDep, Limit, Offset, ServicesDep
from app.models.reporting import Report, ReportParameters

router = APIRouter(prefix="/conferences/{conference_id}/reports", tags=["reports"])


class ReportOutput(BaseModel):
    report: Report
    refreshed_at: datetime | None
    limit: int
    offset: int
    rows: list[dict[str, JsonValue]]


@router.get("/{report}")
async def report(
    conference_id: UUID,
    report: Report,
    actor: ActorDep,
    services: ServicesDep,
    start: Annotated[date, Query(description="Inclusive UTC cohort or schedule date")],
    end: Annotated[date, Query(description="Exclusive UTC date")],
    as_of: AwareDatetime | None = None,
    waiting_hours: Annotated[int, Query(ge=0, le=8760)] = 24,
    limit: Limit = 50,
    offset: Offset = 0,
) -> ReportOutput:
    rows, refreshed_at = await services.reporting.run(
        actor,
        conference_id,
        report,
        ReportParameters(start, end, as_of or datetime.now(UTC), waiting_hours, limit, offset),
    )
    return ReportOutput(
        report=report,
        refreshed_at=refreshed_at,
        limit=limit,
        offset=offset,
        rows=jsonable_encoder(rows),
    )
