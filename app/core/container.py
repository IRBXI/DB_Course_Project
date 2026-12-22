from dataclasses import dataclass
from datetime import timedelta

from app.core.config import Settings
from app.integrations.security import Argon2PasswordHasher
from app.repositories.postgres.access import PostgresPersonRoleRepository
from app.repositories.postgres.catalog import PostgresCatalogRepository
from app.repositories.postgres.conferences import (
    PostgresConferenceConditionsRepository,
    PostgresConferenceManagementRepository,
    PostgresLocationRepository,
)
from app.repositories.postgres.connection import Connection
from app.repositories.postgres.registrations import PostgresAttendeeRegistrationRepository
from app.repositories.postgres.reporting import PostgresReportRepository
from app.repositories.postgres.speakers import (
    PostgresPresentationRepository,
    PostgresSpeakerApplicationRepository,
)
from app.services.access import AuthenticationService, AuthorizationService
from app.services.catalog import CatalogService
from app.services.conferences import ConferenceManagementService
from app.services.registrations import AttendeeRegistrationService
from app.services.reporting import ReportingService
from app.services.speakers import SpeakerManagementService


@dataclass(frozen=True)
class Services:
    authentication: AuthenticationService
    authorization: AuthorizationService
    conferences: ConferenceManagementService
    registrations: AttendeeRegistrationService
    speakers: SpeakerManagementService
    reporting: ReportingService
    catalog: CatalogService


def build_services(
    connection: Connection, settings: Settings, hasher: Argon2PasswordHasher
) -> Services:
    people = PostgresPersonRoleRepository(connection)
    access = AuthorizationService(people)
    presentations = PostgresPresentationRepository(connection)
    conferences = ConferenceManagementService(
        PostgresConferenceManagementRepository(connection),
        PostgresConferenceConditionsRepository(connection),
        PostgresLocationRepository(connection),
        access,
    )
    registrations = AttendeeRegistrationService(
        PostgresAttendeeRegistrationRepository(connection), access
    )
    return Services(
        authentication=AuthenticationService(
            people,
            hasher,
            timedelta(minutes=settings.session_ttl_minutes),
        ),
        authorization=access,
        conferences=conferences,
        registrations=registrations,
        speakers=SpeakerManagementService(
            PostgresSpeakerApplicationRepository(connection),
            presentations,
            conferences,
            registrations,
            access,
        ),
        reporting=ReportingService(PostgresReportRepository(connection), access),
        catalog=CatalogService(PostgresCatalogRepository(connection)),
    )
