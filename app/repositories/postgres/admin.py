from psycopg import Connection, sql

RUNTIME_ROLE = "conference_app"
REFRESH_ROLE = "conference_reporter"

READ_TABLES = (
    "persons",
    "roles",
    "person_roles",
    "sessions",
    "countries",
    "regions",
    "cities",
    "venues",
    "rooms",
    "conference_requests",
    "conference_request_history",
    "conferences",
    "conference_history",
    "role_assignments",
    "registration_options",
    "speaker_requirements",
    "registrations",
    "registration_facts",
    "v_registration_details",
    "v_speaker_application_details",
    "v_conference_details",
    "v_presentation_details",
    "payments",
    "payment_events",
    "speaker_applications",
    "speaker_application_history",
    "speaker_application_requirements",
    "moderation_decisions",
    "presentations",
    "presentation_speakers",
    "v_conference_overview",
    "v_moderation_queue",
    "mv_payment_daily",
    "report_refreshes",
)
INSERT_TABLES = (
    "sessions",
    "venues",
    "rooms",
    "conference_requests",
    "conference_request_history",
    "conferences",
    "conference_history",
    "role_assignments",
    "registration_options",
    "speaker_requirements",
    "speaker_applications",
    "speaker_application_history",
    "speaker_application_requirements",
    "presentations",
    "presentation_speakers",
)
UPDATE_TABLES = (
    "venues",
    "rooms",
    "conference_requests",
    "conferences",
    "role_assignments",
    "registration_options",
    "speaker_requirements",
    "speaker_applications",
    "speaker_application_requirements",
    "presentations",
)
DELETE_TABLES = (
    "sessions",
    "venues",
    "rooms",
    "registration_options",
    "speaker_requirements",
    "speaker_application_requirements",
    "presentation_speakers",
)
SEQUENCES = (
    "conference_request_history_id_seq",
    "conference_history_id_seq",
    "speaker_application_history_id_seq",
)


def provision_roles(connection: Connection, runtime_password: str, refresh_password: str) -> None:
    if min(len(runtime_password), len(refresh_password)) < 12:
        raise ValueError("Both dedicated database roles need passwords of at least 12 characters.")
    with connection.transaction():
        database, schema = connection.execute(
            "SELECT current_database(), current_schema()"
        ).fetchone()
        for role, password in ((RUNTIME_ROLE, runtime_password), (REFRESH_ROLE, refresh_password)):
            target = sql.Identifier(role)
            exists = connection.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)
            ).fetchone()
            command = sql.SQL("ALTER ROLE") if exists else sql.SQL("CREATE ROLE")
            connection.execute(
                sql.SQL(
                    "{} {} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD {}"
                ).format(command, target, sql.Literal(password))
            )
            connection.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(database), target
                )
            )
            connection.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), target)
            )
        for kind, tables in (
            ("SELECT", READ_TABLES),
            ("INSERT", INSERT_TABLES),
            ("UPDATE", UPDATE_TABLES),
            ("DELETE", DELETE_TABLES),
        ):
            _grant(connection, sql.SQL(kind), "TABLE", schema, tables, RUNTIME_ROLE)
        _grant(connection, sql.SQL("USAGE"), "SEQUENCE", schema, SEQUENCES, RUNTIME_ROLE)
        _grant(
            connection,
            sql.SQL("UPDATE (first_name, last_name, middle_name, phone, sex, birth_date)"),
            "TABLE",
            schema,
            ("persons",),
            RUNTIME_ROLE,
        )
        for name, signature in (
            ("create_attendee", "text, text, text"),
            ("register_participant", "uuid, uuid, uuid, text"),
            ("cancel_participation", "uuid, uuid"),
            ("pay_registration", "uuid, uuid"),
            ("confirm_payment", "uuid, uuid"),
        ):
            connection.execute(
                sql.SQL("GRANT EXECUTE ON FUNCTION {}({}) TO {}").format(
                    sql.Identifier(schema, name), sql.SQL(signature), sql.Identifier(RUNTIME_ROLE)
                )
            )
        _grant(
            connection,
            sql.SQL("SELECT"),
            "TABLE",
            schema,
            ("v_registration_details", "payments", "report_refreshes"),
            REFRESH_ROLE,
        )
        _grant(
            connection,
            sql.SQL("UPDATE (refreshed_at)"),
            "TABLE",
            schema,
            ("report_refreshes",),
            REFRESH_ROLE,
        )
        connection.execute(
            sql.SQL("ALTER MATERIALIZED VIEW {} OWNER TO {}").format(
                sql.Identifier(schema, "mv_payment_daily"),
                sql.Identifier(REFRESH_ROLE),
            )
        )
        _grant(connection, sql.SQL("SELECT"), "TABLE", schema, ("mv_payment_daily",), RUNTIME_ROLE)


def _grant(
    connection: Connection,
    action: sql.SQL,
    kind: str,
    schema: str,
    names: tuple[str, ...],
    role: str,
) -> None:
    connection.execute(
        sql.SQL("GRANT {} ON {} {} TO {}").format(
            action,
            sql.SQL(kind),
            sql.SQL(", ").join(sql.Identifier(schema, n) for n in names),
            sql.Identifier(role),
        )
    )


def refresh_reports(connection: Connection) -> None:
    with connection.transaction():
        connection.execute("REFRESH MATERIALIZED VIEW mv_payment_daily")
        connection.execute(
            "UPDATE report_refreshes SET refreshed_at = clock_timestamp() WHERE name = 'mv_payment_daily'"
        )
