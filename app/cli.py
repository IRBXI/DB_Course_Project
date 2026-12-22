import argparse
import json
import os
from dataclasses import asdict
from datetime import date
from getpass import getpass
from pathlib import Path
from uuid import UUID

import psycopg
from argon2 import PasswordHasher

from app.core.config import Settings
from app.models.access import Role
from app.repositories.postgres.admin import provision_roles, refresh_reports
from app.repositories.postgres.data_tools import import_registrations, seed_dataset
from app.repositories.postgres.migrations import migrate

DEFAULT_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage the conference backend database.")
    commands = parser.add_subparsers(dest="command", required=True)
    migrations = commands.add_parser("migrate")
    migrations.add_argument("--directory", type=Path, default=DEFAULT_MIGRATIONS)
    user = commands.add_parser("create-user")
    user.add_argument("email")
    user.add_argument("--name", required=True)
    user.add_argument("--role", choices=list(Role), action="append", required=True)
    commands.add_parser("seed-demo-venue")
    venue = commands.add_parser("add-venue")
    venue.add_argument("--country", required=True)
    venue.add_argument("--region", required=True)
    venue.add_argument("--city", required=True)
    venue.add_argument("--name", required=True)
    venue.add_argument("--street")
    venue.add_argument("--house")
    venue.add_argument("--capacity", type=int, required=True)
    room = commands.add_parser("add-room")
    room.add_argument("venue_id", type=UUID)
    room.add_argument("--name", required=True)
    room.add_argument("--capacity", type=int, required=True)
    commands.add_parser("provision-roles")
    commands.add_parser("refresh-reports")
    data = commands.add_parser("seed")
    data.add_argument("profile", choices=["demo", "benchmark"])
    data.add_argument("--rows", type=int)
    data.add_argument("--seed", type=int, default=41)
    data.add_argument("--base-date", type=date.fromisoformat, default=date(2026, 12, 17))
    importer = commands.add_parser("import-registrations")
    importer.add_argument("filename", type=Path)
    importer.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    try:
        if args.command == "migrate":
            with psycopg.connect(Settings().conninfo) as connection:
                applied = migrate(connection, args.directory)
            print("\n".join(applied) if applied else "Database schema is up to date.")
        elif args.command == "create-user":
            create_user(args)
        elif args.command == "add-venue":
            add_venue(args)
        elif args.command == "add-room":
            add_room(args)
        elif args.command == "provision-roles":
            with psycopg.connect(Settings().conninfo) as connection:
                provision_roles(
                    connection,
                    os.getenv("APP_DB_PASSWORD", ""),
                    os.getenv("REPORT_DB_PASSWORD", ""),
                )
        elif args.command == "refresh-reports":
            with psycopg.connect(Settings().conninfo) as connection:
                refresh_reports(connection)
            print("Payment daily totals refreshed.")
        elif args.command == "seed":
            default_rows = 1200 if args.profile == "demo" else 100000
            with psycopg.connect(Settings().conninfo) as connection:
                summary = seed_dataset(
                    connection,
                    profile=args.profile,
                    rows=args.rows or default_rows,
                    seed=args.seed,
                    base_date=args.base_date,
                    password=os.getenv("DEMO_PASSWORD", ""),
                )
            print(json.dumps(summary, ensure_ascii=False))
        elif args.command == "import-registrations":
            with psycopg.connect(Settings().conninfo) as connection:
                result = import_registrations(
                    connection, args.filename, dry_run=args.dry_run
                )
            print(json.dumps(asdict(result)))
        else:
            with psycopg.connect(Settings().conninfo) as connection:
                connection.execute(
                    (DEFAULT_MIGRATIONS / "demo_venue.sql").read_text(encoding="utf-8")
                )
            print("Demo venue: Moscow, Conference Hall, 150 seats.")
    except psycopg.errors.UniqueViolation:
        parser.exit(1, "An object with these unique values already exists.\n")
    except (OSError, ValueError, psycopg.Error) as error:
        parser.exit(1, f"Command failed: {error}\n")


def create_user(args: argparse.Namespace) -> None:
    email = args.email.strip().lower()
    name = args.name.strip()
    if not email or "@" not in email or len(email) > 254 or not name or "\0" in email + name:
        raise ValueError("Provide a valid email address and display name.")
    password = getpass("Password (at least 12 characters): ")
    if not 12 <= len(password) <= 1024:
        raise ValueError("Password length must be between 12 and 1024 characters.")
    if password != getpass("Repeat password: "):
        raise ValueError("The passwords differ.")
    password_hash = PasswordHasher().hash(password)
    with psycopg.connect(Settings().conninfo) as connection:
        person_id = connection.execute(
            "INSERT INTO persons (email, display_name, password_hash) VALUES (%s, %s, %s) RETURNING id",
            (email, name, password_hash),
        ).fetchone()[0]
        for role in sorted(set(args.role)):
            connection.execute(
                "INSERT INTO person_roles (person_id, role) VALUES (%s, %s)", (person_id, role)
            )
    print(f"User {person_id} created.")


def add_venue(args: argparse.Namespace) -> None:
    with psycopg.connect(Settings().conninfo) as connection:
        country_id = connection.execute(
            """INSERT INTO countries (name) VALUES (%s)
               ON CONFLICT (name) DO UPDATE SET name = excluded.name RETURNING id""",
            (args.country,),
        ).fetchone()[0]
        region_id = connection.execute(
            """INSERT INTO regions (country_id, name) VALUES (%s, %s)
               ON CONFLICT (country_id, name) DO UPDATE SET name = excluded.name RETURNING id""",
            (country_id, args.region),
        ).fetchone()[0]
        city_id = connection.execute(
            """INSERT INTO cities (region_id, name) VALUES (%s, %s)
               ON CONFLICT (region_id, name) DO UPDATE SET name = excluded.name RETURNING id""",
            (region_id, args.city),
        ).fetchone()[0]
        venue_id = connection.execute(
            """INSERT INTO venues (city_id, name, capacity, street, house)
               VALUES (%s, %s, %s, %s, %s) RETURNING id""",
            (city_id, args.name, args.capacity, args.street, args.house),
        ).fetchone()[0]
    print(f"Venue {venue_id} created.")


def add_room(args: argparse.Namespace) -> None:
    with psycopg.connect(Settings().conninfo) as connection:
        room_id = connection.execute(
            "INSERT INTO rooms (venue_id, name, capacity) VALUES (%s, %s, %s) RETURNING id",
            (args.venue_id, args.name, args.capacity),
        ).fetchone()[0]
    print(f"Room {room_id} created.")


if __name__ == "__main__":
    main()
