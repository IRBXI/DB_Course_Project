"""Run comparative PostgreSQL plans and write amplification measurements on the benchmark DB."""

import argparse
import json
import os
import platform
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median

import psycopg
from psycopg import sql

from app.core.config import Settings
from app.models.reporting import Report
from app.repositories.postgres.data_tools import seed_dataset
from app.repositories.postgres.migrations import migrate
from app.repositories.postgres.reporting import load_query

ROOT = Path(__file__).resolve().parents[1]
REPORTS = (Report.MODERATION_QUEUE, Report.PENDING_PAYMENTS, Report.CONFERENCE_PROGRAM)
INDEXES = (
    "idx_moderation_queue_period",
    "idx_registration_awaiting_period",
    "idx_payment_event_latest",
    "idx_presentation_program_order",
)


def explain(connection, query, parameters):
    return connection.execute(
        "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query, parameters
    ).fetchone()[0][0]


def capture(connection, report, parameters, rounds, output, label):
    explain(connection, load_query(report), parameters)
    plans = [explain(connection, load_query(report), parameters) for _ in range(rounds)]
    typical = sorted(plans, key=lambda p: p["Execution Time"])[rounds // 2]
    (output / f"{report.value}-{label}.json").write_text(json.dumps(typical, indent=2))
    return {
        "execution_ms": median(p["Execution Time"] for p in plans),
        "shared_hit": median(p["Plan"].get("Shared Hit Blocks", 0) for p in plans),
        "shared_read": median(p["Plan"].get("Shared Read Blocks", 0) for p in plans),
        "planning_ms": median(p["Planning Time"] for p in plans),
        "operators": operators(typical["Plan"]),
        "samples_ms": [p["Execution Time"] for p in plans],
    }


def operators(node):
    own = node["Node Type"] + (f" ({node['Index Name']})" if "Index Name" in node else "")
    return [own] + [n for child in node.get("Plans", []) for n in operators(child)]


def write_cost(connection, parameters, rounds):
    query = """
    UPDATE registrations SET registered_at = registered_at + interval '1 minute'
    WHERE id IN (SELECT id FROM v_registration_details WHERE conference_id = %(conference_id)s
                 AND status = 'awaiting_payment' ORDER BY id LIMIT 100)
    """
    samples = []
    for _ in range(rounds):
        connection.execute("SAVEPOINT measurement_write")
        plan = explain(connection, query, parameters)
        connection.execute("ROLLBACK TO SAVEPOINT measurement_write")
        connection.execute("RELEASE SAVEPOINT measurement_write")
        samples.append(plan["Execution Time"])
    return {"median_ms": median(samples), "samples_ms": samples}


def markdown(results):
    rows = [
        "# Сравнение планов на PostgreSQL",
        "",
        f"Набор содержит {results['rows']} регистраций. "
        f"В каждой серии {results['rounds']} измерений после прогрева.",
        "",
        "| Запрос | Медиана до, мс | Медиана после, мс | Буферы hit/read до | Буферы hit/read после |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for report in REPORTS:
        b = results["before"][report.value]
        a = results["after"][report.value]
        rows.append(
            f"| {report.value} | {b['execution_ms']:.3f} | {a['execution_ms']:.3f} "
            f"| {b['shared_hit']:.0f}/{b['shared_read']:.0f} | {a['shared_hit']:.0f}/{a['shared_read']:.0f} |"
        )
    write_before, write_after = (results[k]["write"]["median_ms"] for k in ("before", "after"))
    rows.extend(
        [
            "",
            f"Медиана обновления пакета до 100 регистраций — "
            f"{write_before:.3f} мс до и {write_after:.3f} мс после. "
            "Каждый прогон обновления откатывался.",
            "",
            "Исходные планы, параметры и значения отдельных прогонов — в JSON рядом с таблицей.",
            "",
        ]
    )
    return "\n".join(rows)


class RollbackMeasurement(Exception):
    pass


def benchmark(output: Path, rows: int, rounds: int) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(Settings().conninfo, autocommit=True) as db:
        database = db.execute("SELECT current_database()").fetchone()[0]
        if "benchmark" not in database:
            raise ValueError(
                "Use the dedicated benchmark database (its name must contain benchmark)."
            )
        migrate(db, ROOT / "migrations")
        seed_dataset(
            db,
            profile="benchmark",
            rows=rows,
            seed=41,
            base_date=date(2026, 12, 17),
            password=os.environ["DEMO_PASSWORD"],
        )
        actual_rows = db.execute("SELECT count(*) FROM registrations").fetchone()[0]
        if actual_rows != rows:
            raise ValueError(f"Benchmark database has {actual_rows} registrations, expected {rows}.")
        db.execute("ANALYZE")
        config = db.execute("""
            SELECT id, (starts_at AT TIME ZONE 'UTC')::date, (ends_at AT TIME ZONE 'UTC')::date
            FROM conferences
            WHERE id = md5('benchmark-41:conference:1')::uuid
        """).fetchone()
        conference_id, starts, ends = config
        common = {
            "conference_id": conference_id,
            "start": starts - timedelta(days=70),
            "end": ends + timedelta(days=1),
            "as_of": datetime.combine(starts, datetime.min.time(), UTC),
            "waiting_hours": 24,
            "limit": 50,
            "offset": 0,
        }
        parameters = {report: common.copy() for report in REPORTS}
        parameters[Report.CONFERENCE_PROGRAM].update({"start": starts, "end": starts + timedelta(days=1)})
        results = {
            "rows": rows,
            "rounds": rounds,
            "postgres": db.execute("SHOW server_version").fetchone()[0],
            "host": platform.machine(),
            "seed": 41,
            "settings": dict(
                db.execute(
                    "SELECT name, setting FROM pg_settings WHERE name IN ('shared_buffers', 'work_mem', 'random_page_cost')"
                ).fetchall()
            ),
            "parameters": {r.value: values for r, values in parameters.items()},
        }
        try:
            with db.transaction():
                for index in INDEXES:
                    db.execute(sql.SQL("DROP INDEX IF EXISTS {}").format(sql.Identifier(index)))
                for label in ("before", "after"):
                    if label == "after":
                        db.execute((ROOT / "migrations" / "005_workload_indexes.sql").read_text())
                    results[label] = {
                        report.value: capture(db, report, parameters[report], rounds, output, label)
                        for report in REPORTS
                    }
                    results[label]["write"] = write_cost(db, common, rounds)
                results["index_bytes"] = dict(
                    db.execute(
                        """
                    SELECT index_name, pg_relation_size(index_name::regclass)
                    FROM unnest(%s::text[]) AS names(index_name)
                """,
                        (list(INDEXES),),
                    ).fetchall()
                )
                raise RollbackMeasurement
        except RollbackMeasurement:
            pass
    (output / "benchmark.json").write_text(
        json.dumps(results, indent=2, default=str), encoding="utf-8"
    )
    (output / "benchmark.md").write_text(markdown(results), encoding="utf-8")
    print(markdown(results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100000)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--output", type=Path, default=Path("artifacts"))
    args = parser.parse_args()
    if args.rounds < 3:
        parser.error("Use at least three measured rounds.")
    benchmark(args.output, args.rows, args.rounds)


if __name__ == "__main__":
    main()
