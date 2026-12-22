import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import UUID

from argon2 import PasswordHasher
from psycopg import Connection, Error

DATA_SQL = Path(__file__).resolve().parents[3] / "sql" / "seed_dataset.sql"
CSV_FIELDS = ["person_id", "conference_id", "option_id", "note"]


@dataclass(frozen=True)
class ImportResult:
    rows: int
    dry_run: bool


class ImportRejected(ValueError):
    def __init__(self, total: int, errors: list[str]):
        self.total = total
        self.errors = errors
        super().__init__(f"{total} import error(s). " + " | ".join(errors))


def seed_dataset(
    connection: Connection,
    *,
    profile: str,
    rows: int,
    seed: int,
    base_date: date,
    password: str,
) -> dict:
    minimum = {"demo": 1000, "benchmark": 100000}[profile]
    if not minimum <= rows <= 1_000_000 or not 0 <= seed <= 1_000_000:
        raise ValueError(
            f"{profile} requires {minimum} to 1000000 registrations and a seed from 0 to 1000000."
        )
    if not 12 <= len(password) <= 1024:
        raise ValueError("Provide a demo account password of at least 12 characters.")
    if not date(2000, 1, 1) <= base_date <= date(2050, 1, 1):
        raise ValueError("The base date must be between 2000 and 2050.")
    namespace = f"{profile}-{seed}"
    configuration = {
        "rows": rows,
        "seed": seed,
        "base_date": base_date.isoformat(),
        "profile": profile,
    }
    with connection.transaction():
        connection.execute("SET LOCAL TIME ZONE 'UTC'")
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (namespace,))
        # Seeding is atomic, so the first conference marks a completed run.
        if connection.execute(
            "SELECT 1 FROM conferences WHERE id = md5(%s)::uuid",
            (f"{namespace}:conference:1",),
        ).fetchone():
            return {"profile": profile, "seed": seed, "already_seeded": True}
        connection.execute("""
            CREATE TEMP TABLE seed_parameters (
                namespace text, profile text, row_count integer, seed integer, base_date date,
                conference_count integer, password_hash text
            ) ON COMMIT DROP
        """)
        connection.execute(
            "INSERT INTO seed_parameters VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (
                namespace,
                profile,
                rows,
                seed,
                base_date,
                max(20, (rows + 299) // 300),
                PasswordHasher().hash(password),
            ),
        )
        connection.execute(DATA_SQL.read_text(encoding="utf-8"))
        counts = connection.execute("""
            SELECT (SELECT count(*) FROM seed_conferences),
                   (SELECT count(*) FROM seed_registrations),
                   (SELECT count(*) FROM seed_speakers),
                   (SELECT count(*) FROM payments p JOIN seed_registrations r ON r.id = p.registration_id),
                   (SELECT count(*) FROM presentations p JOIN seed_speakers s ON s.talk_id = p.id
                    WHERE p.room_id IS NOT NULL)
        """).fetchone()
        connection.execute(
            "DROP TABLE seed_speakers, seed_registrations, seed_venues, seed_conferences, seed_parameters"
        )
        configuration["counts"] = dict(
            zip(
                (
                    "conferences",
                    "registrations",
                    "speaker_applications",
                    "payments",
                    "scheduled_presentations",
                ),
                counts,
            )
        )
    return {
        **configuration,
        "administrator": f"catalog_admin@{namespace}.example.test",
        "organizer": f"organizer@{namespace}.example.test",
        "chair": f"chair@{namespace}.example.test",
    }


def import_registrations(
    connection: Connection, filename: Path, *, dry_run: bool = False
) -> ImportResult:
    with connection.transaction():
        connection.execute("""
            CREATE TEMP TABLE staged_registrations (
                line_number integer, person_id uuid, conference_id uuid, option_id uuid, note text
            ) ON COMMIT DROP
        """)
        imported = _copy_csv(connection, filename)
        _check_staged_rows(connection)
        if dry_run:
            connection.execute("DROP TABLE staged_registrations")
            return ImportResult(imported, True)
        try:
            connection.execute("""
                DO $$
                DECLARE row staged_registrations%ROWTYPE;
                BEGIN
                    FOR row IN SELECT * FROM staged_registrations ORDER BY conference_id, person_id LOOP
                        BEGIN
                            PERFORM register_participant(row.person_id, row.conference_id, row.option_id, row.note);
                        EXCEPTION WHEN OTHERS THEN
                            RAISE EXCEPTION USING ERRCODE = SQLSTATE, MESSAGE = SQLERRM,
                                DETAIL = format('CSV row %s', row.line_number);
                        END;
                    END LOOP;
                END;
                $$;
            """)
        except Error as error:
            detail = error.diag.message_detail or "transaction"
            raise ImportRejected(1, [f"{detail}: {error.diag.message_primary}"]) from error
        connection.execute("DROP TABLE staged_registrations")
        return ImportResult(imported, False)


def _copy_csv(connection: Connection, filename: Path) -> int:
    invalid = 0
    imported = 0
    errors: list[str] = []
    with filename.open(encoding="utf-8-sig", newline="") as stream, connection.cursor() as cursor:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames != CSV_FIELDS:
            raise ImportRejected(
                1, ["Use columns person_id,conference_id,option_id,note in this order."]
            )
        try:
            with cursor.copy("COPY staged_registrations FROM STDIN") as copy:
                for row in reader:
                    try:
                        meaningful = [UUID(row[key]) for key in CSV_FIELDS[:3]]
                        note = row["note"]
                        if None in row or note is None or "\0" in note or len(note) > 4000:
                            raise ValueError(
                                "Use four columns and a note of at most 4000 characters."
                            )
                        copy.write_row((reader.line_num, *meaningful, note))
                        imported += 1
                    except (ValueError, TypeError, AttributeError) as error:
                        invalid += 1
                        if len(errors) < 20:
                            errors.append(f"CSV row {reader.line_num}: {error}")
        except (csv.Error, UnicodeError) as error:
            raise ImportRejected(1, [f"CSV row {reader.line_num}: {error}"]) from error
    if invalid:
        raise ImportRejected(invalid, errors)
    if imported == 0:
        raise ImportRejected(1, ["The import is empty."])
    return imported


def _check_staged_rows(connection: Connection) -> None:
    findings = connection.execute("""
        WITH staged AS (
            SELECT s.*, count(*) OVER (PARTITION BY person_id, conference_id) AS copies
            FROM staged_registrations s
        ), failures AS (
            SELECT s.line_number,
                CASE WHEN c.id IS NULL OR c.status <> 'published' THEN 'Published conference not found'
                     WHEN p.id IS NULL THEN 'Person not found'
                     WHEN o.id IS NULL THEN 'Option does not belong to this conference'
                     WHEN a.status = 'revoked' THEN 'Attendee assignment has been revoked'
                     WHEN s.copies > 1 OR r.id IS NOT NULL THEN 'Duplicate registration'
                END AS message
            FROM staged s LEFT JOIN persons p ON p.id = s.person_id
            LEFT JOIN conferences c ON c.id = s.conference_id
            LEFT JOIN registration_options o ON o.id = s.option_id AND o.conference_id = s.conference_id
            LEFT JOIN role_assignments a ON a.person_id = s.person_id
                AND a.conference_id = s.conference_id AND a.role = 'attendee'
            LEFT JOIN v_registration_details r ON r.person_id = s.person_id AND r.conference_id = s.conference_id
        )
        SELECT line_number, message, count(*) OVER () FROM failures WHERE message IS NOT NULL
        ORDER BY line_number LIMIT 20
    """).fetchall()
    if findings:
        raise ImportRejected(
            findings[0][2], [f"CSV row {row}: {message}" for row, message, _ in findings]
        )
