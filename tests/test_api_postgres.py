import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.core.config import Settings
from app.main import create_app
from app.repositories.postgres.migrations import migrate

pytestmark = pytest.mark.postgres
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION_FILES = sorted(path.name for path in MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql"))
API = "/api/v1"
VENUE_ID = "44444444-0000-4000-8000-000000000004"
PASSWORD = "example-test-password"


@pytest.fixture
def isolated_database():
    base_dsn = os.getenv("TEST_DATABASE_URL")
    if not base_dsn and os.getenv("RUN_POSTGRES_TESTS") == "1":
        base_dsn = Settings().conninfo
    if not base_dsn:
        pytest.skip("Set TEST_DATABASE_URL to run the PostgreSQL tests.")
    schema = sql.Identifier(f"test_conference_{uuid4().hex}")
    with psycopg.connect(base_dsn, autocommit=True) as administration:
        administration.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        dsn = make_conninfo(base_dsn, options=f"-c search_path={schema.as_string()}")
        try:
            yield dsn
        finally:
            administration.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


@pytest.fixture
def database(isolated_database):
    dsn = isolated_database
    with psycopg.connect(dsn) as connection:
        assert migrate(connection, MIGRATIONS) == MIGRATION_FILES
        assert migrate(connection, MIGRATIONS) == []
        seed = (MIGRATIONS / "demo_venue.sql").read_text(encoding="utf-8")
        connection.execute(seed)
        connection.execute(seed)
        encoded = PasswordHasher().hash(PASSWORD)
        for name, role in {
            "organizer": "organizer",
            "other-organizer": "organizer",
            "chair": "chair",
            "speaker": "speaker",
            "free-attendee": "attendee",
            "competitive-attendee": "attendee",
            "paid-attendee": "attendee",
            "catalog-admin": "catalog_admin",
        }.items():
            person_id = uuid4()
            connection.execute(
                "INSERT INTO persons (id, email, display_name, password_hash) VALUES (%s, %s, %s, %s)",
                (person_id, f"{name}@example.test", name, encoded),
            )
            connection.execute("INSERT INTO person_roles VALUES (%s, %s)", (person_id, role))
    return dsn


def _ok(response, expected=200):
    assert response.status_code == expected, response.text
    return response.json()


def _login(client, name):
    session = _ok(
        client.post(
            f"{API}/auth/login",
            json={
                "email": f"{name}@example.test",
                "password": PASSWORD,
            },
        )
    )
    return {"Authorization": f"Bearer {session['access_token']}"}


def _publish(client, organizer, chair):
    request = _ok(
        client.post(
            f"{API}/conference-requests",
            headers=organizer,
            json={
                "topic": "Conference",
                "starts_at": "2030-05-01T00:00:00Z",
                "ends_at": "2030-05-02T23:59:59Z",
                "min_capacity": 50,
                "supporting_document": "proposal.pdf",
            },
        ),
        201,
    )
    path = f"{API}/conference-requests/{request['id']}"
    assert request["details"]["city_id"] is None
    assert request["details"]["starts_at"] == "2030-05-01T00:00:00Z"
    candidates = _ok(client.get(f"{path}/venues", headers=organizer))
    assert candidates[0]["id"] == VENUE_ID
    _ok(client.patch(path, json={"venue_id": VENUE_ID}, headers=organizer))
    selected = _ok(client.get(path, headers=organizer))["details"]
    assert selected["city_id"] == "44444444-0000-4000-8000-000000000003"
    assert _ok(client.post(f"{path}/register", headers=organizer))["status"] == "submitted"
    assert client.post(f"{path}/approve", headers=organizer).status_code == 403
    rejected = _ok(client.post(f"{path}/reject", headers=chair, json={"comment": "Review topic"}))
    assert rejected["status"] == "rejected"
    _ok(client.patch(path, json={"topic": "Conference revised"}, headers=organizer))
    _ok(client.post(f"{path}/register", headers=organizer))
    assert (
        _ok(client.post(f"{path}/approve", headers=chair, json={"comment": "Approved"}))["status"]
        == "approved"
    )
    approvals = _ok(client.get(f"{path}/approvals", headers=organizer))
    assert [(item["decision"], item["comment"]) for item in approvals] == [
        ("approved", "Approved"),
        ("rejected", "Review topic"),
    ]
    published = _ok(
        client.post(
            f"{API}/conferences/register",
            headers=organizer,
            json={
                "request_id": request["id"],
                "registration_options": [
                    {"mode": "free"},
                    {"mode": "competitive"},
                    {"mode": "paid", "amount_minor": 12500},
                ],
                "speaker_requirements": [
                    {"criterion": "materials", "materials_required": True},
                    {"criterion": "technical_accuracy", "description": "Check the content."},
                ],
                "name": "Annual conference",
                "starts_at": "2030-05-01T08:00:00Z",
                "ends_at": "2030-05-02T18:00:00Z",
            },
        ),
        201,
    )
    conference_id = published["id"]
    assert published["name"] == "Annual conference"
    assert published["organizer_id"] == request["organizer_id"]
    details = _ok(client.get(f"{API}/conferences/{conference_id}"))
    assert details["organizer_id"] == request["organizer_id"]
    assignments = _ok(
        client.get(f"{API}/conferences/{conference_id}/role-assignments", headers=organizer)
    )
    assert {item["role"] for item in assignments} == {"organizer", "chair"}
    assert all(item["assigned_at"] and item["status"] == "active" for item in assignments)
    listed = {row["id"]: row for row in _ok(client.get(f"{API}/conferences"))}
    assert listed[conference_id]["organizer_id"] == request["organizer_id"]
    options = _ok(client.get(f"{API}/conferences/{conference_id}/registration-options"))
    return conference_id, {option["terms"]["mode"]: option["id"] for option in options}


def _check_speaker_flow(
    client, conference_id, organizer, other_organizer, free_option_id, coauthor_id
):
    speaker = _login(client, "speaker")
    profile = _ok(
        client.patch(
            f"{API}/auth/profile",
            headers=speaker,
            json={
                "first_name": "Ada",
                "last_name": "Lovelace",
                "birth_date": "1990-12-10",
            },
        )
    )
    assert profile["first_name"] == "Ada"
    assert profile["sex"] == "not stated"
    profile_url = f"{API}/auth/profile"
    updated = _ok(client.patch(profile_url, headers=speaker, json={"sex": "female"}))
    assert updated["sex"] == "female"
    assert client.patch(profile_url, headers=speaker, json={"sex": "unknown"}).status_code == 422
    assert _ok(client.get(profile_url, headers=speaker))["sex"] == "female"
    draft = {"conference_id": conference_id, "title": "Talk", "abstract": "Abstract"}
    assert (
        client.post(f"{API}/speaker-applications", headers=speaker, json=draft).status_code == 409
    )
    registration = _ok(
        client.post(
            f"{API}/registrations",
            headers=speaker,
            json={
                "conference_id": conference_id,
                "option_id": free_option_id,
            },
        ),
        201,
    )
    item = _ok(
        client.post(
            f"{API}/speaker-applications",
            headers=speaker,
            json={
                "conference_id": conference_id,
                "title": "Talk",
                "abstract": "Abstract",
                "registration_id": registration["id"],
                "content": "Talk transcript",
            },
        ),
        201,
    )
    assert item["registration_id"] == registration["id"]
    path = f"{API}/speaker-applications/{item['id']}"
    moderation_path = f"{API}/moderation/speaker-applications/{item['id']}"
    assert client.get(moderation_path, headers=organizer).status_code == 404
    assert client.post(f"{path}/submit", headers=speaker).status_code == 422
    _ok(client.patch(path, headers=speaker, json={"materials_url": "https://example.test/talk"}))
    assert _ok(client.post(f"{path}/submit", headers=speaker))["status"] == "submitted"
    assert client.post(f"{moderation_path}/accept", headers=other_organizer).status_code == 403
    checks = _ok(client.get(f"{moderation_path}/requirements", headers=organizer))
    assert len(checks) == 2
    requirement_id = checks[0]["requirement_id"]
    assert (
        _ok(
            client.put(
                f"{moderation_path}/requirements/{requirement_id}",
                headers=organizer,
                json={"passed": True},
            )
        )["passed"]
        is True
    )
    assert (
        client.put(
            f"{moderation_path}/requirements/{uuid4()}", headers=organizer, json={"passed": True}
        ).status_code
        == 404
    )
    _ok(
        client.post(
            f"{moderation_path}/revision",
            headers=organizer,
            json={"comment": "Expand the abstract"},
        )
    )
    _ok(client.patch(path, headers=speaker, json={"abstract": "Revised abstract"}))
    _ok(client.post(f"{path}/submit", headers=speaker))
    assert _ok(client.post(f"{moderation_path}/accept", headers=organizer))["status"] == "accepted"
    assert _ok(client.get(f"{path}/status", headers=speaker))["status"] == "accepted"
    assert client.patch(path, headers=speaker, json={"title": "Changed"}).status_code == 409
    decisions = _ok(client.get(f"{path}/decisions", headers=speaker))
    assert [item["decision"] for item in decisions] == ["revision", "accepted"]
    rooms = _ok(client.get(f"{API}/conferences/{conference_id}/rooms"))
    schedule = f"{API}/presentations/{item['presentation_id']}/schedule"
    details = {
        "room_id": rooms[0]["id"],
        "starts_at": "2030-05-01T09:00:00Z",
        "ends_at": "2030-05-01T10:00:00Z",
        "speaker_ids": [coauthor_id],
    }
    assert (
        client.put(
            schedule, headers=organizer, json={**details, "room_id": str(uuid4())}
        ).status_code
        == 422
    )
    assert client.put(schedule, headers=other_organizer, json=details).status_code == 403
    talk = _ok(client.put(schedule, headers=organizer, json=details))
    assert set(talk["speaker_ids"]) == {item["speaker_id"], coauthor_id}
    assert talk["details"]["content"] == "Talk transcript"
    program = _ok(client.get(f"{API}/conferences/{conference_id}/presentations"))
    assert [entry["id"] for entry in program] == [talk["id"]]
    assert program[0]["starts_at"] == talk["starts_at"]
    assert "content" not in program[0] and "materials_url" not in program[0]
    assert (
        client.patch(
            f"{API}/conferences/{conference_id}",
            headers=organizer,
            json={
                "starts_at": "2030-05-01T11:00:00Z",
            },
        ).status_code
        == 409
    )


def test_conference_flows_on_postgres(database):
    app = create_app(Settings(_env_file=None, database_url=database))
    with TestClient(app) as client:
        assert _ok(client.get("/health/ready"))["status"] == "ok"
        assert client.get("/docs").status_code == 200
        paths = _ok(client.get(f"{API}/openapi.json"))["paths"]
        assert paths[API + "/payments/{registration_id}/confirm"]["post"]
        assert client.get(f"{API}/auth/me").status_code == 401
        assert (
            client.post(
                f"{API}/auth/login",
                json={
                    "email": "chair@example.test",
                    "password": "wrong",
                },
            ).status_code
            == 401
        )
        organizer = _login(client, "organizer")
        other_organizer = _login(client, "other-organizer")
        chair = _login(client, "chair")
        conference_id, options = _publish(client, organizer, chair)

        free = _login(client, "free-attendee")
        free_payload = {"conference_id": conference_id, "option_id": options["free"]}
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(
                executor.map(
                    lambda _: client.post(f"{API}/registrations", headers=free, json=free_payload),
                    range(2),
                )
            )
        assert sorted(response.status_code for response in responses) == [201, 409]
        free_item = next(response.json() for response in responses if response.status_code == 201)
        assert free_item["status"] == "confirmed"

        competitive = _login(client, "competitive-attendee")
        data = {"conference_id": conference_id, "option_id": options["competitive"]}
        assert (
            _ok(client.post(f"{API}/registrations", headers=competitive, json=data), 201)["status"]
            == "competitive_review"
        )

        paid = _login(client, "paid-attendee")
        paid_data = {"conference_id": conference_id, "option_id": options["paid"]}
        registration = _ok(client.post(f"{API}/registrations", headers=paid, json=paid_data), 201)
        registration_id = registration["id"]
        path = f"{API}/registrations/{registration_id}"
        assert registration["status"] == "awaiting_payment"
        assert client.get(path, headers=free).status_code == 403

        confirmation_path = f"{API}/payments/{registration_id}/confirm"
        assert client.post(confirmation_path).status_code == 401
        for headers in (paid, other_organizer):
            assert client.post(confirmation_path, headers=headers).status_code == 403
        assert _ok(client.get(f"{path}/status", headers=paid))["status"] == "awaiting_payment"
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(
                lambda _: client.post(confirmation_path, headers=organizer), range(2)
            ))
        assert all(_ok(result)["status"] == "confirmed" for result in results)
        assert _ok(client.get(f"{path}/status", headers=paid))["status"] == "confirmed"

        _check_speaker_flow(
            client,
            conference_id,
            organizer,
            other_organizer,
            options["free"],
            free_item["person_id"],
        )

        conference_path = f"{API}/conferences/{conference_id}"
        assert (
            _ok(client.post(f"{conference_path}/cancel", headers=organizer))["status"]
            == "cancelled"
        )
        assert client.get(conference_path).status_code == 404
        assert _ok(client.post(f"{conference_path}/redo", headers=organizer))["status"] == "pending"
        assert (
            _ok(client.post(f"{conference_path}/approve", headers=chair))["status"] == "published"
        )

        assert client.post(f"{API}/auth/logout", headers=organizer).status_code == 204
        assert client.get(f"{API}/auth/me", headers=organizer).status_code == 401
        invalid = client.post(f"{API}/registrations", headers=paid, json={"option_id": "bad"})
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"

    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM payment_events").fetchone() == (1,)
        assert connection.execute(
            "SELECT count(*) FROM registration_history WHERE registration_id = %s",
            (registration_id,),
        ).fetchone() == (2,)
        assert connection.execute("SELECT count(*) FROM registration_facts").fetchone() == (3,)


def test_migration_of_existing_project_data(isolated_database, tmp_path):
    initial = MIGRATIONS / "001_schema.sql"
    (tmp_path / initial.name).write_bytes(initial.read_bytes())
    organizer, request = uuid4(), uuid4()
    with psycopg.connect(isolated_database) as db:
        assert migrate(db, tmp_path) == [initial.name]
        db.execute((MIGRATIONS / "demo_venue.sql").read_text())
        city = db.execute("SELECT city_id FROM venues").fetchone()[0]
        db.execute(
            "INSERT INTO persons (id, email, display_name, password_hash) VALUES (%s, %s, %s, %s)",
            (organizer, "old@example.test", "Existing organizer", "unused"),
        )
        db.execute("""
            INSERT INTO conference_requests
                (id, organizer_id, topic, starts_at, ends_at, requirements, min_capacity, city_id, status)
            VALUES (%s, %s, 'Existing draft', now(), now() + interval '1 day', '', 20, %s, 'draft')
        """, (request, organizer, city))
        db.commit()
        assert migrate(db, MIGRATIONS) == MIGRATION_FILES[1:]
        assert db.execute(
            "SELECT organizer_id, topic, archived_at FROM conference_requests WHERE id = %s",
            (request,),
        ).fetchone() == (organizer, "Existing draft", None)
        assert db.execute("SELECT venue_id FROM conference_requests").fetchone() == (None,)


def test_confirmed_erd_cardinalities_are_database_constraints(database):
    with psycopg.connect(database) as connection:
        columns = connection.execute(
            """SELECT table_name, column_name, is_nullable FROM information_schema.columns
               WHERE table_schema = current_schema() AND (
                    (table_name, column_name) IN (
                        ('conference_requests', 'city_id'), ('conferences', 'venue_id'),
                        ('payments', 'registration_id'),
                        ('speaker_applications', 'registration_id')
                    )
               )"""
        ).fetchall()
        assert set(columns) == {
            ("payments", "registration_id", "NO"),
            ("speaker_applications", "registration_id", "NO"),
        }
        definition = connection.execute(
            """SELECT pg_get_constraintdef(oid) FROM pg_constraint
               WHERE conrelid = 'payments'::regclass AND contype = 'u'"""
        ).fetchall()
        assert ("UNIQUE (registration_id)",) in definition
