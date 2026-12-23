import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.models.access import Actor, Role
from app.models.conferences import OptionTerms, ParticipationMode, RequestDetails
from app.models.errors import Forbidden, InvalidInput
from app.services.access import AuthenticationService, AuthorizationService
from app.services.registrations import AttendeeRegistrationService


def test_attendee_pays_as_authenticated_person():
    repository = AsyncMock()
    service = AttendeeRegistrationService(repository, AsyncMock(spec=AuthorizationService))
    actor = Actor(uuid4(), frozenset({Role.ATTENDEE}))
    registration_id = uuid4()
    asyncio.run(service.pay(actor, registration_id))
    repository.pay.assert_awaited_once_with(registration_id, actor.id)


def test_payment_uses_authenticated_actor():
    repository = AsyncMock()
    service = AttendeeRegistrationService(repository, AsyncMock(spec=AuthorizationService))
    actor = Actor(uuid4(), frozenset({Role.ORGANIZER}))
    registration_id = uuid4()

    asyncio.run(service.confirm_payment(actor, registration_id))

    repository.confirm_payment.assert_awaited_once_with(registration_id, actor.id)


def test_registration_wrong_role_never_calls_repository():
    registrations = AsyncMock()
    access = AsyncMock(spec=AuthorizationService)
    access.is_assigned.return_value = False
    service = AttendeeRegistrationService(registrations, access)
    actor = Actor(uuid4(), frozenset({Role.CHAIR}))

    with pytest.raises(Forbidden):
        asyncio.run(service.register(actor, uuid4(), uuid4(), ""))

    registrations.register.assert_not_awaited()


def test_invalid_dates_and_paid_option():
    with pytest.raises(InvalidInput):
        RequestDetails("Conference", datetime(2030, 5, 2, tzinfo=UTC), datetime(2030, 5, 1, tzinfo=UTC))
    with pytest.raises(InvalidInput):
        OptionTerms(ParticipationMode.PAID)


def test_registration_normalizes_email_and_stores_only_hash():
    repository, hasher = AsyncMock(), AsyncMock()
    repository.create_attendee.return_value = uuid4()
    hasher.hash.return_value = "encoded"
    service = AuthenticationService(repository, hasher, timedelta(hours=1))
    password = uuid4().hex

    actor = asyncio.run(service.register(" User@Example.test ", "Student", password))

    hasher.hash.assert_awaited_once_with(password)
    repository.create_attendee.assert_awaited_once_with("user@example.test", "Student", "encoded")
    assert actor == Actor(repository.create_attendee.return_value, frozenset({Role.ATTENDEE}))
