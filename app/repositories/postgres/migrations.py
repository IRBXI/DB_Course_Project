import re
from hashlib import sha256
from pathlib import Path

from psycopg import Connection

migration_name = re.compile(r"^(\d+)_.*\.sql$")


def migrate(connection: Connection, directory: Path) -> list[str]:
    versions: dict[int, Path] = {}
    for path in directory.glob("*.sql"):
        match = migration_name.fullmatch(path.name)
        if not match:
            continue
        version = int(match[1])
        if version in versions:
            raise ValueError(f"Duplicate migration version: {version}")
        versions[version] = path

    if not versions:
        raise ValueError(f"No migrations found in {directory}")

    applied_now: list[str] = []
    with connection.transaction():
        # Transaction-level lock shared by every invocation of this migration runner.
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (7_276_300_192,))
        connection.execute(
            """CREATE TABLE IF NOT EXISTS schema_migrations (
                   version integer CONSTRAINT schema_migrations_pkey PRIMARY KEY,
                   filename text NOT NULL,
                   checksum text NOT NULL,
                   applied_at timestamptz NOT NULL DEFAULT now()
               )"""
        )
        applied = {
            version: (filename, checksum)
            for version, filename, checksum in connection.execute(
                "SELECT version, filename, checksum FROM schema_migrations"
            ).fetchall()
        }
        missing = applied.keys() - versions.keys()
        if missing:
            raise ValueError(f"Applied migrations are missing locally: {sorted(missing)}")
        for version, path in sorted(versions.items()):
            content = path.read_bytes()
            checksum = sha256(content).hexdigest()
            if version in applied:
                applied_name, applied_checksum = applied[version]
                if applied_name != path.name or applied_checksum != checksum:
                    raise ValueError(f"An applied migration was changed: {path.name}")
                continue
            if version < max(applied, default=0):
                raise ValueError(f"New migrations must follow existing versions: {path.name}")
            connection.execute(content.decode("utf-8"))
            connection.execute(
                "INSERT INTO schema_migrations (version, filename, checksum) VALUES (%s, %s, %s)",
                (version, path.name, checksum),
            )
            applied_now.append(path.name)
    return applied_now
