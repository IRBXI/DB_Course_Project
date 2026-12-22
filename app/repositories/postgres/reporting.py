from dataclasses import asdict
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from app.models.reporting import Report, ReportParameters
from app.repositories.postgres.connection import Connection

QUERY_DIR = Path(__file__).with_name("queries")


@lru_cache
def load_query(report: Report) -> str:
    return (QUERY_DIR / f"{report.value}.sql").read_text(encoding="utf-8")


class PostgresReportRepository:
    def __init__(self, connection: Connection):
        self.connection = connection

    async def run(
        self, conference_id: UUID, report: Report, parameters: ReportParameters
    ) -> list[dict]:
        cursor = await self.connection.execute(
            load_query(report), {"conference_id": conference_id, **asdict(parameters)}
        )
        return await cursor.fetchall()

    async def receipts_refreshed_at(self) -> datetime | None:
        cursor = await self.connection.execute(
            "SELECT refreshed_at FROM report_refreshes WHERE name = 'mv_payment_daily'"
        )
        row = await cursor.fetchone()
        return row["refreshed_at"] if row else None
