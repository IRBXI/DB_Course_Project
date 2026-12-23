"""Exercise the API on a seeded instance with manual payment confirmation."""

import os
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import httpx

API = "/api/v1"


def check(client, method, path, *, headers=None, data=None, expected=200):
    response = client.request(method, API + path, headers=headers, json=data)
    if response.status_code != expected:
        raise RuntimeError(
            f"{method} {path}: expected {expected}, received {response.status_code}: {response.text}"
        )
    return response.json()


def run():
    base_url = os.getenv("SMOKE_API_URL", "http://127.0.0.1:8000")
    password = os.environ["DEMO_PASSWORD"]
    namespace = os.getenv("SMOKE_DATASET_NAMESPACE", "demo-41")
    slug = uuid4().hex[:8]
    day = datetime.now(UTC).date() + timedelta(days=40)

    with httpx.Client(base_url=base_url, timeout=12, trust_env=False) as client:

        def login(account):
            session = check(
                client,
                "POST",
                "/auth/login",
                data={
                    "email": f"{account}@{namespace}.example.test",
                    "password": password,
                },
            )
            return {"Authorization": f"Bearer {session['access_token']}"}

        organizer, chair, admin = (login(role) for role in ("organizer", "chair", "catalog_admin"))
        attendee, speaker = login("attendee6"), login("attendee5")
        city = check(client, "GET", "/catalog/cities?query=Москва", headers=admin)[0]
        venue = check(
            client,
            "POST",
            "/catalog/venues",
            headers=admin,
            expected=201,
            data={
                "city_id": city["id"],
                "name": f"Демо {slug}",
                "capacity": 100,
            },
        )
        room = check(
            client,
            "POST",
            f"/catalog/venues/{venue['id']}/rooms",
            headers=admin,
            expected=201,
            data={"name": "Главный", "capacity": 80},
        )
        request = check(
            client,
            "POST",
            "/conference-requests",
            headers=organizer,
            expected=201,
            data={
                "topic": f"Контрольный запуск {slug}",
                "starts_at": datetime.combine(day, time.min, UTC).isoformat(),
                "ends_at": datetime.combine(day, time.max, UTC).isoformat(),
                "venue_id": venue["id"],
            },
        )
        request_path = f"/conference-requests/{request['id']}"
        check(client, "POST", request_path + "/register", headers=organizer)
        check(client, "POST", request_path + "/approve", headers=chair)
        conference = check(
            client,
            "POST",
            "/conferences/register",
            headers=organizer,
            expected=201,
            data={
                "request_id": request["id"],
                "registration_options": [
                    {"mode": "free", "name": "Бесплатная"},
                    {"mode": "paid", "name": "Платная", "amount_minor": 12500},
                ],
                "speaker_requirements": [
                    {"criterion": "relevance", "description": "Соответствие секции"}
                ],
            },
        )
        conference_id = conference["id"]
        options = {
            option["terms"]["mode"]: option["id"]
            for option in check(client, "GET", f"/conferences/{conference_id}/registration-options")
        }
        reg = check(
            client,
            "POST",
            "/registrations",
            headers=attendee,
            expected=201,
            data={
                "conference_id": conference_id,
                "option_id": options["paid"],
            },
        )
        check(
            client,
            "POST",
            f"/payments/{reg['id']}/confirm",
            headers=organizer,
        )
        assert (
            check(client, "GET", f"/registrations/{reg['id']}/payment", headers=attendee)["status"]
            == "confirmed"
        )

        speaker_registration = check(
            client,
            "POST",
            "/registrations",
            headers=speaker,
            expected=201,
            data={
                "conference_id": conference_id,
                "option_id": options["free"],
            },
        )
        application = check(
            client,
            "POST",
            "/speaker-applications",
            headers=speaker,
            expected=201,
            data={
                "conference_id": conference_id,
                "registration_id": speaker_registration["id"],
                "title": "Сопоставление данных",
                "abstract": "Контрольная заявка",
            },
        )
        check(client, "POST", f"/speaker-applications/{application['id']}/submit", headers=speaker)
        moderation_path = f"/moderation/speaker-applications/{application['id']}"
        criterion = check(client, "GET", moderation_path + "/requirements", headers=organizer)[0]
        check(
            client,
            "PUT",
            moderation_path + f"/requirements/{criterion['requirement_id']}",
            headers=organizer,
            data={"passed": True},
        )
        check(client, "POST", moderation_path + "/accept", headers=organizer)
        slot = datetime.combine(day, time(hour=10), UTC)
        check(
            client,
            "PUT",
            f"/presentations/{application['presentation_id']}/schedule",
            headers=organizer,
            data={
                "room_id": room["id"],
                "starts_at": slot.isoformat(),
                "ends_at": (slot + timedelta(minutes=30)).isoformat(),
            },
        )
        program = check(client, "GET", f"/conferences/{conference_id}/presentations")
        assert program[0]["id"] == application["presentation_id"]
        today = datetime.now(UTC).date()
        report = check(
            client,
            "GET",
            f"/conferences/{conference_id}/reports/registration_funnel?start={today}&end={today + timedelta(days=1)}",
            headers=organizer,
        )
        assert report["rows"][0]["registrations"] == 2 and report["rows"][0]["confirmed"] == 2
        print("API smoke: approval, payment, moderation, schedule, and SQL report passed.")


if __name__ == "__main__":
    run()
