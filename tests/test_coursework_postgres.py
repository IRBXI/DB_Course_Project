import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from test_api_postgres import (
    API,
    _login,
    _ok,
    _publish,
)
from test_api_postgres import database as database
from test_api_postgres import isolated_database as isolated_database

from app.core.config import Settings
from app.main import create_app
from app.repositories.postgres.admin import (
    REFRESH_ROLE,
    RUNTIME_ROLE,
    provision_roles,
    refresh_reports,
)
from app.repositories.postgres.data_tools import ImportRejected, import_registrations, seed_dataset

pytestmark = pytest.mark.postgres
MOCK_DB_PASSWORD = "isolated-coursework-db-passphrase"


@pytest.fixture
def app_client(database):
    with TestClient(
        create_app(
            Settings(_env_file=None, database_url=database)
        )
    ) as client:
        yield client


def _person(connection, name):
    return connection.execute(
        "SELECT id FROM persons WHERE email = %s", (f"{name}@example.test",)
    ).fetchone()[0]


def _conference(client):
    organizer = _login(client, "organizer")
    chair = _login(client, "chair")
    conference_id, options = _publish(client, organizer, chair)
    return organizer, chair, conference_id, options


def _fail_trigger(database, table, operation, *, drop=False):
    commands = {
        ("payments", "INSERT"): (
            "CREATE TRIGGER test_fail BEFORE INSERT ON payments FOR EACH ROW EXECUTE FUNCTION test_failure()",
            "DROP TRIGGER test_fail ON payments",
        ),
        ("registrations", "UPDATE"): (
            "CREATE TRIGGER test_fail BEFORE UPDATE OF status ON registrations FOR EACH ROW EXECUTE FUNCTION test_failure()",
            "DROP TRIGGER test_fail ON registrations",
        ),
    }
    with psycopg.connect(database) as db:
        db.execute("""CREATE OR REPLACE FUNCTION test_failure() RETURNS trigger LANGUAGE plpgsql
                      AS $$ BEGIN RAISE EXCEPTION USING ERRCODE = 'P1002', MESSAGE = 'Test-only failure'; END; $$""")
        db.execute(commands[(table, operation)][int(drop)])


def test_attendee_payment(database, app_client):
    client = app_client
    organizer, _, conf, options = _conference(client)
    attendee = _login(client, "paid-attendee")
    other = _login(client, "free-attendee")
    reg = _ok(client.post(
        f"{API}/registrations", headers=attendee,
        json={"conference_id": conf, "option_id": options["paid"]},
    ), 201)
    path = f"{API}/registrations/{reg['id']}"
    assert client.post(path + "/pay").status_code == 401
    assert client.post(path + "/pay", headers=other).status_code == 403
    assert _ok(client.get(path + "/payment", headers=attendee))["status"] == "pending"
    receipt = _ok(client.post(path + "/pay", headers=attendee))
    assert receipt["status"] == "confirmed"
    assert _ok(client.post(path + "/pay", headers=attendee)) == receipt
    assert _ok(client.post(f"{API}/payments/{reg['id']}/confirm", headers=organizer)) == receipt
    assert _ok(client.get(path, headers=attendee))["status"] == "confirmed"
    with psycopg.connect(database) as db:
        assert db.execute(
            "SELECT pg_typeof(event_id)::text, source FROM payment_events"
        ).fetchall() == [("uuid", "demo")]


def test_composite_business_operations_rollback_every_row(database, app_client):
    client = app_client
    organizer, _, conf, options = _conference(client)
    attendee = _login(client, "paid-attendee")
    data = {"conference_id": conf, "option_id": options["paid"]}
    _fail_trigger(database, "payments", "INSERT")
    assert client.post(f"{API}/registrations", headers=attendee, json=data).status_code == 422
    with psycopg.connect(database) as db:
        for query in (
            "SELECT count(*) FROM registrations",
            "SELECT count(*) FROM payments",
            "SELECT count(*) FROM registration_history",
            "SELECT count(*) FROM business_audit",
            "SELECT count(*) FROM role_assignments WHERE role = 'attendee'",
        ):
            assert db.execute(query).fetchone() == (0,)
    _fail_trigger(database, "payments", "INSERT", drop=True)
    reg = _ok(client.post(f"{API}/registrations", headers=attendee, json=data), 201)
    confirm = f"{API}/payments/{reg['id']}/confirm"
    _fail_trigger(database, "registrations", "UPDATE")
    assert client.post(confirm, headers=organizer).status_code == 422
    with psycopg.connect(database) as db:
        assert db.execute("SELECT status FROM registrations").fetchone() == ("awaiting_payment",)
        assert db.execute("SELECT status FROM payments").fetchone() == ("pending",)
        assert db.execute("SELECT count(*) FROM payment_events").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM business_audit").fetchone() == (2,)
    _fail_trigger(database, "registrations", "UPDATE", drop=True)
    assert _ok(client.post(confirm, headers=organizer))["status"] == "confirmed"
    assert _ok(client.post(confirm, headers=organizer))["status"] == "confirmed"
    with psycopg.connect(database) as db:
        assert db.execute(
            "SELECT pg_typeof(event_id)::text, source FROM payment_events"
        ).fetchall() == [("uuid", "manual")]
        changes = db.execute("""
            SELECT entity, operation, before_data ->> 'status', after_data ->> 'status'
            FROM business_audit ORDER BY id
        """).fetchall()
        assert changes == [
            ("registrations", "INSERT", None, "awaiting_payment"),
            ("payments", "INSERT", None, "pending"),
            ("payments", "UPDATE", "pending", "confirmed"),
            ("registrations", "UPDATE", "awaiting_payment", "confirmed"),
        ]


def _staged_talk(database, conference_id, option_id, name):
    app_id, talk_id = uuid4(), uuid4()
    with psycopg.connect(database) as db:
        speaker_id = _person(db, name)
        reg_id = db.execute(
            "SELECT id FROM register_participant(%s, %s, %s, '')",
            (speaker_id, conference_id, option_id),
        ).fetchone()[0]
        db.execute(
            """INSERT INTO speaker_applications(id, status, registration_id, topic)
               VALUES (%s, 'accepted', %s, 'Test talk')""",
            (app_id, reg_id),
        )
        db.execute(
            """INSERT INTO presentations(id, application_id, title, abstract)
               VALUES (%s, %s, 'Test talk', '')""",
            (talk_id, app_id),
        )
    return talk_id


def test_two_connections_prevent_double_booking(database, app_client):
    client = app_client
    organizer, chair, conf_a, opts_a = _conference(client)
    conf_b, opts_b = _publish(client, organizer, chair)
    talks = [
        _staged_talk(database, conf_a, opts_a["free"], "speaker"),
        _staged_talk(database, conf_b, opts_b["free"], "speaker"),
    ]
    rooms = _ok(client.get(f"{API}/conferences/{conf_a}/rooms"))
    room_id = rooms[0]["id"]
    dates = ("2030-05-01T10:00:00Z", "2030-05-01T11:00:00Z")
    with psycopg.connect(database) as db:
        db.execute("CREATE TABLE demonstration_unprotected (room_id uuid, during tstzrange)")
    barrier = Barrier(2)

    def simulate_unprotected(_):
        with psycopg.connect(database) as db:
            assert db.execute("SELECT count(*) FROM demonstration_unprotected").fetchone() == (0,)
            barrier.wait(timeout=10)
            db.execute(
                "INSERT INTO demonstration_unprotected VALUES (%s, tstzrange(%s, %s, '[)'))",
                (room_id, *dates),
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(simulate_unprotected, talks))
    with psycopg.connect(database) as db:
        assert db.execute("SELECT count(*) FROM demonstration_unprotected").fetchone() == (2,)
    print("Без ограничения две независимые транзакции записали пересекающиеся слоты.")

    barrier = Barrier(2)

    def reserve(talk_id):
        try:
            with psycopg.connect(database) as db:
                db.execute("SELECT 1")
                barrier.wait(timeout=10)
                db.execute(
                    "UPDATE presentations SET room_id = %s, starts_at = %s, ends_at = %s WHERE id = %s",
                    (room_id, *dates, talk_id),
                )
        except psycopg.errors.ExclusionViolation as error:
            return talk_id, error.sqlstate
        return talk_id, "committed"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(reserve, reversed(talks)))
    assert {state for _, state in outcomes} == {"committed", "23P01"}
    print(
        "После добавления EXCLUDE один слот зафиксирован; вторая транзакция получила SQLSTATE 23P01."
    )
    loser = next(talk for talk, state in outcomes if state == "23P01")
    endpoint = f"{API}/presentations/{loser}/schedule"
    details = {"room_id": room_id, "starts_at": dates[0], "ends_at": dates[1]}
    conflict = client.put(endpoint, headers=organizer, json=details)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "room_schedule_conflict"
    _ok(
        client.put(
            endpoint,
            headers=organizer,
            json={
                **details,
                "starts_at": dates[1],
                "ends_at": "2030-05-01T12:00:00Z",
            },
        )
    )
    with psycopg.connect(database) as db:
        assert db.execute(
            "SELECT count(*) FROM presentations WHERE room_id IS NOT NULL"
        ).fetchone() == (2,)


def test_reporting_known_totals_and_api_scope(database, app_client):
    client = app_client
    organizer, chair, conf, options = _conference(client)
    with psycopg.connect(database) as db:
        regs = []
        for name, mode in (
            ("paid-attendee", "paid"),
            ("free-attendee", "free"),
            ("competitive-attendee", "paid"),
        ):
            rid = db.execute(
                "SELECT id FROM register_participant(%s, %s, %s, '')",
                (_person(db, name), conf, options[mode]),
            ).fetchone()[0]
            db.execute(
                "UPDATE registrations SET registered_at = '2030-04-04T01:00Z' WHERE id = %s", (rid,)
            )
            regs.append(rid)
    confirm = f"{API}/payments/{regs[0]}/confirm"
    assert _ok(client.post(confirm, headers=organizer))["status"] == "confirmed"
    with psycopg.connect(database) as db:
        # Fix the receipt date for daily receipts independently of the server clock.
        db.execute(
            "UPDATE payments SET confirmed_at = '2030-04-04T06:00Z' WHERE registration_id = %s",
            (regs[0],),
        )
        app_id = uuid4()
        db.execute(
            """
            INSERT INTO speaker_applications(id, status, registration_id, topic, created_at)
            VALUES (%s, 'submitted', %s, 'Control application', '2030-04-04 01:00Z')
        """,
            (app_id, regs[1]),
        )
        db.execute(
            """
            INSERT INTO speaker_application_requirements (application_id, requirement_id, passed)
            SELECT %s, id, CASE WHEN criterion = 'materials' THEN false END
            FROM speaker_requirements WHERE conference_id = %s
        """,
            (app_id, conf),
        )

    def report(key, headers=organizer, **extra):
        return client.get(
            f"{API}/conferences/{conf}/reports/{key}",
            headers=headers,
            params={
                "start": "2030-04-04",
                "end": "2030-04-06",
                "as_of": "2030-04-06T00:00:00Z",
                **extra,
            },
        )

    assert report("conference_overview", headers=_login(client, "other-organizer")).status_code == 403
    assert report("conference_overview", headers=chair).status_code == 200
    assert report("conference_overview", end="2032-01-01").status_code == 422
    assert _ok(report("conference_overview"))["rows"][0]["registered"] == 3
    assert _ok(report("moderation_queue"))["rows"][0]["topic"] == "Control application"
    assert _ok(report("pending_payments"))["rows"][0]["registration_id"] == str(regs[2])
    assert _ok(report("conference_program"))["rows"] == [] and _ok(report("speaker_ranking"))["rows"] == []
    criteria = _ok(report("application_criteria_issues"))["rows"][0]
    assert len(criteria["failed_criteria"]) == 1 and len(criteria["unchecked_criteria"]) == 1
    data = _ok(report("registration_funnel"))["rows"]
    assert [(r["registrations"], r["confirmed"], r["paid_confirmed"]) for r in data] == [
        (3, 2, 1),
        (0, 0, 0),
    ]
    assert data[0]["payment_rate"] == 0.5 and data[1]["payment_rate"] is None

    before = _ok(report("daily_receipts"))
    assert [r["amount_minor"] for r in before["rows"]] == [0, 0]
    with psycopg.connect(database) as db:
        refresh_reports(db)
    after = _ok(report("daily_receipts"))
    assert [r["amount_minor"] for r in after["rows"]] == [12500, 0]
    assert [r["cumulative_amount_minor"] for r in after["rows"]] == [12500, 12500]
    assert after["refreshed_at"] >= before["refreshed_at"]


def test_catalog_collections_and_limited_database_role(database, app_client):
    with psycopg.connect(database) as db:
        provision_roles(db, MOCK_DB_PASSWORD, MOCK_DB_PASSWORD)
    runtime_dsn = make_conninfo(database, user=RUNTIME_ROLE, password=MOCK_DB_PASSWORD)
    reporter_dsn = make_conninfo(database, user=REFRESH_ROLE, password=MOCK_DB_PASSWORD)
    with psycopg.connect(runtime_dsn) as db:
        checks = db.execute("""
            SELECT has_schema_privilege(current_schema(), 'CREATE'),
                   has_table_privilege('business_audit', 'INSERT'),
                   has_table_privilege('payments', 'UPDATE'),
                   has_function_privilege('register_participant(uuid,uuid,uuid,text)', 'EXECUTE')
        """).fetchone()
        assert checks == (False, False, False, True)
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute("CREATE TABLE forbidden_table (id integer)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute("DELETE FROM business_audit")
    with psycopg.connect(reporter_dsn) as db:
        refresh_reports(db)
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute("SELECT * FROM persons")

    settings = Settings(
        _env_file=None, database_url=runtime_dsn
    )
    with TestClient(create_app(settings)) as client:
        organizer, _, conf, options = _conference(client)
        admin = _login(client, "catalog-admin")
        attendee = _login(client, "free-attendee")
        assert client.get(f"{API}/catalog/venues", headers=attendee).status_code == 403
        city = _ok(client.get(f"{API}/catalog/cities?query=Moscow", headers=admin))[0]["id"]
        venue = _ok(
            client.post(
                f"{API}/catalog/venues",
                headers=admin,
                json={
                    "city_id": city,
                    "name": "Temporary Venue",
                    "capacity": 110,
                },
            ),
            201,
        )
        venue_path = f"{API}/catalog/venues/{venue['id']}"
        assert _ok(client.get(venue_path, headers=admin))["name"] == "Temporary Venue"
        room = _ok(
            client.post(venue_path + "/rooms", headers=admin, json={"name": "Lab", "capacity": 50}),
            201,
        )
        room_path = venue_path + "/rooms/" + room["id"]
        assert (
            _ok(client.put(room_path, headers=admin, json={"name": "Updated", "capacity": 60}))[
                "capacity"
            ]
            == 60
        )
        assert client.delete(venue_path, headers=admin).status_code == 409
        assert client.delete(room_path, headers=admin).status_code == 204
        assert client.delete(venue_path, headers=admin).status_code == 204
        assert client.get(venue_path, headers=admin).status_code == 404
        assert _ok(client.get(f"{API}/conferences?city=Moscow&limit=1"))[0]["id"] == conf
        assert _ok(client.get(f"{API}/conferences?city=Elsewhere")) == []
        assert (
            client.get(
                f"{API}/conferences?starts_from=2030-06-01&starts_before=2030-05-01"
            ).status_code
            == 422
        )
        reg = _ok(
            client.post(
                f"{API}/registrations",
                headers=attendee,
                json={
                    "conference_id": conf,
                    "option_id": options["free"],
                },
            ),
            201,
        )
        assert (
            client.delete(
                f"{API}/conferences/{conf}/registration-options/{options['free']}",
                headers=organizer,
            ).status_code
            == 409
        )
        assert (
            _ok(client.delete(f"{API}/registrations/{reg['id']}", headers=attendee))["status"]
            == "cancelled"
        )
        assert (
            _ok(
                client.get(
                    f"{API}/persons/{reg['person_id']}/registrations?status=confirmed",
                    headers=attendee,
                )
            )
            == []
        )
        assert (
            _ok(
                client.get(
                    f"{API}/persons/{reg['person_id']}/registrations?status=cancelled",
                    headers=attendee,
                )
            )[0]["id"]
            == reg["id"]
        )
        draft = _ok(
            client.post(
                f"{API}/conference-requests",
                headers=organizer,
                json={
                    "topic": "Temporary draft",
                    "starts_at": "2030-05-01T10:00:00+03:00",
                    "ends_at": "2030-05-02T18:00:00+03:00",
                },
            ),
            201,
        )
        assert datetime.fromisoformat(draft["details"]["starts_at"]).hour == 7
        draft_path = f"{API}/conference-requests/{draft['id']}"
        assert client.delete(draft_path, headers=organizer).status_code == 204
        assert client.get(draft_path, headers=organizer).status_code == 404


def test_import_validation_and_repeatability(database, app_client, tmp_path):
    _, _, conf, options = _conference(app_client)
    invalid = tmp_path / "invalid.csv"
    correct = tmp_path / "correct.csv"
    with psycopg.connect(database) as db:
        people = (_person(db, "free-attendee"), _person(db, "competitive-attendee"))
    for filename, second_option in ((invalid, uuid4()), (correct, options["paid"])):
        with filename.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("person_id", "conference_id", "option_id", "note"))
            writer.writerow((people[0], conf, options["free"], "first import row"))
            writer.writerow((people[1], conf, second_option, "second import row"))
    with psycopg.connect(database) as db:
        with pytest.raises(ImportRejected, match="CSV row 3"):
            import_registrations(db, invalid)
        assert db.execute("SELECT count(*) FROM registrations").fetchone() == (0,)
        assert import_registrations(db, correct, dry_run=True).rows == 2
        assert db.execute("SELECT count(*) FROM registrations").fetchone() == (0,)
        assert import_registrations(db, correct).rows == 2
        with pytest.raises(ImportRejected, match="Duplicate registration"):
            import_registrations(db, correct)
        assert db.execute("SELECT count(*) FROM registrations").fetchone() == (2,)
        assert db.execute("""
            SELECT entity, count(*), bool_or(after_data ? 'note')
            FROM business_audit WHERE operation = 'INSERT' AND before_data IS NULL
            GROUP BY entity ORDER BY entity
        """).fetchall() == [("payments", 1, False), ("registrations", 2, False)]


def test_demo_dataset_counts(database):
    with psycopg.connect(database) as db:
        options = dict(
            profile="demo",
            rows=1200,
            seed=9,
            base_date=date(2026, 12, 17),
            password=MOCK_DB_PASSWORD,
        )
        first = seed_dataset(db, **options)
        assert first["counts"]["registrations"] == 1200
        assert seed_dataset(db, **options)["already_seeded"] is True
        assert db.execute("SELECT count(*) FROM registrations").fetchone() == (1200,)
        statuses = dict(
            db.execute("SELECT status, count(*) FROM payments GROUP BY status").fetchall()
        )
        assert set(statuses) == {"pending", "confirmed", "failed"}


def test_database_rejects_cross_conference_and_cross_venue_references(database, app_client):
    client = app_client
    organizer, chair, conf_a, opts_a = _conference(client)
    conf_b, opts_b = _publish(client, organizer, chair)
    with psycopg.connect(database) as db:
        person = _person(db, "speaker")
        with pytest.raises(psycopg.errors.NoDataFound), db.transaction():
            db.execute(
                "SELECT id FROM register_participant(%s, %s, %s, '')",
                (person, conf_a, opts_b["free"]),
            )
        registration = db.execute(
            "SELECT id FROM register_participant(%s, %s, %s, '')",
            (person, conf_b, opts_b["free"]),
        ).fetchone()[0]
        application_id = db.execute(
            """INSERT INTO speaker_applications (status, registration_id, topic)
               VALUES ('draft', %s, 'Cross-conference talk') RETURNING id""",
            (registration,),
        ).fetchone()[0]
        with pytest.raises(psycopg.errors.ForeignKeyViolation), db.transaction():
            db.execute(
                """INSERT INTO speaker_application_requirements (application_id, requirement_id)
                   SELECT %s, id FROM speaker_requirements WHERE conference_id = %s LIMIT 1""",
                (application_id, conf_a),
            )
        other_room = uuid4()
        far_venue = db.execute(
            """INSERT INTO venues (id, city_id, name, capacity)
               SELECT %s, city_id, 'Other Venue', capacity FROM venues ORDER BY id LIMIT 1 RETURNING id""",
            (uuid4(),),
        ).fetchone()[0]
        db.execute(
            "INSERT INTO rooms (id, venue_id, name, capacity) VALUES (%s, %s, 'Other Room', 20)",
            (other_room, far_venue),
        )
    talk = _staged_talk(database, conf_a, opts_a["free"], "speaker")
    with psycopg.connect(database) as db:
        with pytest.raises(psycopg.errors.ForeignKeyViolation), db.transaction():
            db.execute(
                """
                UPDATE presentations SET room_id = %s, starts_at = '2030-05-01 09:00Z',
                    ends_at = '2030-05-01 10:00Z' WHERE id = %s
            """,
                (other_room, talk),
            )


def test_public_registration_and_login(database):
    with psycopg.connect(database) as db:
        provision_roles(db, MOCK_DB_PASSWORD, MOCK_DB_PASSWORD)
    dsn = make_conninfo(database, user=RUNTIME_ROLE, password=MOCK_DB_PASSWORD)
    settings = Settings(_env_file=None, database_url=dsn)
    password = uuid4().hex
    data = {"email": "Student@example.test", "display_name": " Student ", "password": password}
    path = f"{API}/auth/register"
    with TestClient(create_app(settings)) as client:
        for invalid in (
            {"roles": ["organizer"]},
            {"role": "chair"},
            {"display_name": " "},
            {"password": "x" * 1025},
            {"email": "invalid"},
        ):
            assert client.post(path, json={**data, **invalid}).status_code == 422
        invalid_password = client.post(path, json={**data, "password": "short"})
        assert invalid_password.status_code == 422
        assert invalid_password.json()["error"] == {
            "code": "validation_error",
            "message": "Пароль должен содержать не менее 12 символов.",
        }
        account = _ok(client.post(path, json=data), 201)
        assert account == {"id": account["id"], "roles": ["attendee"]}
        credentials = {"email": data["email"].lower(), "password": password}
        assert client.post(path, json={**data, **credentials}).status_code == 409
        login = _ok(client.post(f"{API}/auth/login", json=credentials))
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        assert _ok(client.get(f"{API}/auth/me", headers=headers)) == account
        assert client.get(f"{API}/catalog/venues", headers=headers).status_code == 403
    with psycopg.connect(dsn) as db:
        name, encoded = db.execute(
            "SELECT display_name, password_hash FROM persons WHERE id = %s", (account["id"],)
        ).fetchone()
        assert name == "Student" and encoded.startswith("$argon2")
        assert not db.execute("SELECT has_table_privilege('person_roles', 'INSERT')").fetchone()[0]


def test_request_city_is_derived_only_from_venue(app_client):
    organizer = _login(app_client, "organizer")
    data = {
        "topic": "Venue selection",
        "starts_at": "2030-05-01T00:00:00Z",
        "ends_at": "2030-05-02T00:00:00Z",
    }
    url = f"{API}/conference-requests"
    for field in ({"city": "Moscow"}, {"city_id": str(uuid4())}):
        assert app_client.post(url, headers=organizer, json=data | field).status_code == 422
    admin = _login(app_client, "catalog-admin")
    venues = _ok(app_client.get(f"{API}/catalog/venues?query=Hall", headers=admin))
    data["venue_id"] = venues[0]["id"]
    request = _ok(app_client.post(url, headers=organizer, json=data), 201)
    assert request["details"]["city"] == "Moscow"
    path = f"{url}/{request['id']}"
    assert app_client.patch(path, headers=organizer, json={"city": "Moscow"}).status_code == 422
    cleared = _ok(app_client.patch(path, headers=organizer, json={"venue_id": None}))
    assert cleared["details"]["city"] is None
    assert cleared["details"]["city_id"] is None
