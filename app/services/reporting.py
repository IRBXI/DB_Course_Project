from datetime import datetime
from uuid import UUID

from app.models.access import Actor, Role
from app.models.errors import Forbidden, InvalidInput
from app.models.reporting import Report, ReportParameters
from app.repositories.postgres.reporting import PostgresReportRepository
from app.services.access import AuthorizationService


class ReportingService:
    def __init__(self, repository: PostgresReportRepository, access: AuthorizationService):
        self.repository = repository
        self.access = access

    async def run(
        self, actor: Actor, conference_id: UUID, report: Report, parameters: ReportParameters
    ) -> tuple[list[dict], datetime | None]:
        if not 0 < (parameters.end - parameters.start).days <= 366:
            raise InvalidInput("Choose a nonempty period of at most 366 days.")
        for role in (Role.ORGANIZER, Role.CHAIR):
            if await self.access.is_assigned(actor.id, role, conference_id):
                break
        else:
            raise Forbidden("The conference report is available to its organizer or chair.")
        rows = await self.repository.run(conference_id, report, parameters)
        refreshed_at = (
            await self.repository.receipts_refreshed_at() if report == Report.DAILY_RECEIPTS else None
        )
        return rows, refreshed_at
