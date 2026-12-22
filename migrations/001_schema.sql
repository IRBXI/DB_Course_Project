CREATE TYPE person_sex AS ENUM (
    'male',
    'female',
    'not stated'
);

CREATE TYPE conference_request_status AS ENUM ('draft', 'submitted', 'approved', 'rejected');
CREATE TYPE conference_status AS ENUM ('published', 'pending', 'rejected', 'cancelled');
CREATE TYPE role_assignment_status AS ENUM ('active', 'revoked');
CREATE TYPE participation_mode AS ENUM ('free', 'competitive', 'paid');
CREATE TYPE registration_status AS ENUM (
    'confirmed', 'competitive_review', 'awaiting_payment', 'payment_failed', 'cancelled'
);
CREATE TYPE payment_status AS ENUM ('pending', 'confirmed', 'failed');
CREATE TYPE payment_event_status AS ENUM ('confirmed', 'failed');
CREATE TYPE speaker_application_status AS ENUM ('draft', 'submitted', 'accepted', 'rejected', 'revision');

CREATE TABLE persons (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT persons_pkey PRIMARY KEY,
    email text NOT NULL CONSTRAINT persons_email_key UNIQUE CONSTRAINT persons_email_check CHECK (email = lower(email)),
    display_name text NOT NULL,
    password_hash text NOT NULL,
    first_name text,
    last_name text,
    middle_name text,
    phone text,
    sex person_sex NOT NULL DEFAULT 'not stated',
    birth_date date
);

CREATE TABLE roles (
    code text CONSTRAINT roles_pkey PRIMARY KEY,
    name text NOT NULL
);

INSERT INTO roles (code, name)
VALUES
    ('chair', 'Генеральный председатель'),
    ('organizer', 'Организатор'),
    ('attendee', 'Участник'),
    ('speaker', 'Спикер');

CREATE TABLE person_roles (
    person_id uuid CONSTRAINT person_roles_person_id_fkey REFERENCES persons ON DELETE CASCADE,
    role text CONSTRAINT person_roles_role_fkey REFERENCES roles,
    CONSTRAINT person_roles_pkey PRIMARY KEY (person_id, ROLE)
);

CREATE TABLE sessions (
    digest text CONSTRAINT sessions_pkey PRIMARY KEY,
    person_id uuid NOT NULL CONSTRAINT sessions_person_id_fkey REFERENCES persons ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

CREATE INDEX sessions_expiry_idx ON sessions (expires_at);

CREATE TABLE countries (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT countries_pkey PRIMARY KEY,
    name text NOT NULL CONSTRAINT countries_name_key UNIQUE
);

CREATE TABLE regions (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT regions_pkey PRIMARY KEY,
    country_id uuid NOT NULL CONSTRAINT regions_country_id_fkey REFERENCES countries,
    name text NOT NULL,
    CONSTRAINT regions_country_id_name_key UNIQUE (country_id, name)
);

CREATE TABLE cities (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT cities_pkey PRIMARY KEY,
    region_id uuid NOT NULL CONSTRAINT cities_region_id_fkey REFERENCES regions,
    name text NOT NULL,
    CONSTRAINT cities_region_id_name_key UNIQUE (region_id, name)
);

CREATE INDEX cities_name_idx ON cities (lower(name));

CREATE TABLE venues (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT venues_pkey PRIMARY KEY,
    city_id uuid NOT NULL CONSTRAINT venues_city_id_fkey REFERENCES cities,
    name text NOT NULL,
    capacity integer NOT NULL CONSTRAINT venues_capacity_check CHECK (capacity > 0),
    street text,
    house text,
    CONSTRAINT venues_city_id_name_key UNIQUE (city_id, name),
    CONSTRAINT venues_id_city_id_key UNIQUE (id, city_id)
);

CREATE TABLE rooms (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT rooms_pkey PRIMARY KEY,
    venue_id uuid NOT NULL CONSTRAINT rooms_venue_id_fkey REFERENCES venues,
    name text NOT NULL,
    capacity integer NOT NULL CONSTRAINT rooms_capacity_check CHECK (capacity > 0),
    CONSTRAINT rooms_venue_id_name_key UNIQUE (venue_id, name)
);

CREATE TABLE conference_requests (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT conference_requests_pkey PRIMARY KEY,
    organizer_id uuid NOT NULL CONSTRAINT conference_requests_organizer_id_fkey REFERENCES persons,
    topic text NOT NULL,
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL,
    requirements text NOT NULL,
    min_capacity integer NOT NULL CONSTRAINT conference_requests_min_capacity_check CHECK (min_capacity > 0),
    city_id uuid CONSTRAINT conference_requests_city_id_fkey REFERENCES cities,
    venue_id uuid CONSTRAINT conference_requests_venue_id_fkey REFERENCES venues,
    status conference_request_status NOT NULL,
    chair_comment text,
    supporting_document text,
    created_at timestamptz DEFAULT now(),
    submitted_at timestamptz,
    CONSTRAINT conference_requests_venue_city_fkey FOREIGN KEY (venue_id, city_id)
        REFERENCES venues (id, city_id),
    CONSTRAINT conference_requests_time_range CHECK (ends_at > starts_at),
    CONSTRAINT conference_requests_check1 CHECK (status = 'draft' OR venue_id IS NOT NULL OR status = 'rejected')
);

CREATE TABLE conference_request_history (
    id bigint GENERATED ALWAYS AS IDENTITY CONSTRAINT conference_request_history_pkey PRIMARY KEY,
    request_id uuid NOT NULL CONSTRAINT conference_request_history_request_id_fkey REFERENCES conference_requests,
    actor_id uuid NOT NULL CONSTRAINT conference_request_history_actor_id_fkey REFERENCES persons,
    status conference_request_status NOT NULL,
    chair_comment text,
    recorded_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX conference_request_history_request_idx ON conference_request_history (request_id, id);

CREATE TABLE conferences (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT conferences_pkey PRIMARY KEY,
    request_id uuid NOT NULL CONSTRAINT conferences_request_id_key UNIQUE CONSTRAINT conferences_request_id_fkey REFERENCES conference_requests,
    status conference_status NOT NULL,
    name text NOT NULL,
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL,
    CONSTRAINT conference_time_range CHECK (ends_at > starts_at)
);

CREATE INDEX conferences_status_date_idx ON conferences (status, starts_at, id);

CREATE TABLE conference_history (
    id bigint GENERATED ALWAYS AS IDENTITY CONSTRAINT conference_history_pkey PRIMARY KEY,
    conference_id uuid NOT NULL CONSTRAINT conference_history_conference_id_fkey REFERENCES conferences,
    actor_id uuid NOT NULL CONSTRAINT conference_history_actor_id_fkey REFERENCES persons,
    status conference_status NOT NULL,
    comment text,
    recorded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE role_assignments (
    person_id uuid CONSTRAINT role_assignments_person_id_fkey REFERENCES persons,
    role text CONSTRAINT role_assignments_role_fkey REFERENCES roles,
    conference_id uuid CONSTRAINT role_assignments_conference_id_fkey REFERENCES conferences,
    assigned_at timestamptz NOT NULL DEFAULT now(),
    status role_assignment_status NOT NULL DEFAULT 'active',
    CONSTRAINT role_assignments_pkey PRIMARY KEY (person_id, ROLE, conference_id)
);

CREATE INDEX role_assignments_conference_idx ON role_assignments (conference_id, ROLE, person_id);

CREATE TABLE registration_options (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT registration_options_pkey PRIMARY KEY,
    conference_id uuid NOT NULL CONSTRAINT registration_options_conference_id_fkey REFERENCES conferences,
    mode participation_mode NOT NULL,
    amount_minor bigint NOT NULL CONSTRAINT registration_options_amount_minor_check CHECK (amount_minor >= 0),
    currency text NOT NULL CONSTRAINT registration_options_currency_check CHECK (currency ~ '^[A-Z]{3}$'),
    name text NOT NULL,
    CONSTRAINT registration_options_check CHECK ((mode = 'paid') = (amount_minor > 0))
);

CREATE TABLE speaker_requirements (
    id uuid NOT NULL DEFAULT gen_random_uuid () CONSTRAINT speaker_requirements_pkey PRIMARY KEY,
    conference_id uuid NOT NULL CONSTRAINT speaker_requirements_conference_id_fkey REFERENCES conferences,
    description text NOT NULL,
    materials_required boolean NOT NULL,
    criterion text NOT NULL
);

CREATE INDEX speaker_requirements_conference_idx ON speaker_requirements (conference_id);

CREATE TABLE registrations (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT registrations_pkey PRIMARY KEY,
    person_id uuid NOT NULL CONSTRAINT registrations_person_id_fkey REFERENCES persons,
    option_id uuid NOT NULL REFERENCES registration_options,
    status registration_status NOT NULL,
    note text NOT NULL,
    registered_at timestamptz DEFAULT now()
);

CREATE INDEX registrations_person_idx ON registrations (person_id, id);

CREATE TABLE registration_history (
    id bigint GENERATED ALWAYS AS IDENTITY CONSTRAINT registration_history_pkey PRIMARY KEY,
    registration_id uuid NOT NULL CONSTRAINT registration_history_registration_id_fkey REFERENCES registrations,
    status registration_status NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX registration_history_confirmed_idx ON registration_history (registration_id, recorded_at)
    WHERE status = 'confirmed';

CREATE VIEW registration_facts AS
SELECT registration_id, min(recorded_at) AS confirmed_at
FROM registration_history
WHERE status = 'confirmed'
GROUP BY registration_id;

CREATE TABLE payments (
    id uuid NOT NULL DEFAULT gen_random_uuid () CONSTRAINT payments_pkey PRIMARY KEY,
    registration_id uuid NOT NULL CONSTRAINT payments_registration_id_key UNIQUE CONSTRAINT payments_registration_id_fkey REFERENCES registrations,
    amount_minor bigint NOT NULL CONSTRAINT payments_amount_minor_check CHECK (amount_minor > 0),
    currency text NOT NULL CONSTRAINT payments_currency_check CHECK (currency ~ '^[A-Z]{3}$'),
    status payment_status NOT NULL,
    confirmed_at timestamptz
);

CREATE TABLE payment_events (
    event_id text CONSTRAINT payment_events_pkey PRIMARY KEY,
    registration_id uuid NOT NULL CONSTRAINT payment_events_registration_id_fkey REFERENCES payments (registration_id),
    status payment_event_status NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    confirmed_at timestamptz
);

CREATE TABLE speaker_applications (
    id uuid DEFAULT gen_random_uuid () CONSTRAINT speaker_applications_pkey PRIMARY KEY,
    status speaker_application_status NOT NULL,
    moderation_comment text,
    registration_id uuid NOT NULL UNIQUE REFERENCES registrations,
    topic text,
    created_at timestamptz DEFAULT now()
);

CREATE TABLE presentations (
    id uuid NOT NULL DEFAULT gen_random_uuid () CONSTRAINT presentations_pkey PRIMARY KEY,
    application_id uuid NOT NULL CONSTRAINT presentations_application_id_key UNIQUE CONSTRAINT presentations_application_id_fkey REFERENCES speaker_applications,
    title text NOT NULL,
    abstract text NOT NULL,
    materials_url text,
    room_id uuid REFERENCES rooms,
    content text,
    starts_at timestamptz,
    ends_at timestamptz,
    CONSTRAINT presentation_schedule CHECK ((room_id IS NULL AND starts_at IS NULL AND ends_at IS NULL) OR (room_id IS NOT NULL AND starts_at IS NOT NULL AND ends_at IS NOT NULL AND ends_at > starts_at))
);

CREATE TABLE speaker_application_history (
    id bigint GENERATED ALWAYS AS IDENTITY CONSTRAINT speaker_application_history_pkey PRIMARY KEY,
    application_id uuid NOT NULL CONSTRAINT speaker_application_history_application_id_fkey REFERENCES speaker_applications,
    actor_id uuid NOT NULL CONSTRAINT speaker_application_history_actor_id_fkey REFERENCES persons,
    status speaker_application_status NOT NULL,
    comment text,
    recorded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE speaker_application_requirements (
    application_id uuid REFERENCES speaker_applications,
    requirement_id uuid REFERENCES speaker_requirements,
    passed boolean,
    CONSTRAINT speaker_application_requirements_pkey PRIMARY KEY (application_id, requirement_id)
);

CREATE INDEX speaker_application_history_decisions_idx
    ON speaker_application_history (application_id, recorded_at, id)
    WHERE status IN ('accepted', 'rejected', 'revision');

CREATE VIEW moderation_decisions AS
SELECT id, application_id, actor_id AS person_id, status AS decision, comment, recorded_at AS decided_at
FROM speaker_application_history
WHERE status IN ('accepted', 'rejected', 'revision');

CREATE TABLE presentation_speakers (
    presentation_id uuid CONSTRAINT presentation_speakers_presentation_id_fkey REFERENCES presentations,
    person_id uuid CONSTRAINT presentation_speakers_person_id_fkey REFERENCES persons,
    CONSTRAINT presentation_speakers_pkey PRIMARY KEY (presentation_id, person_id)
);

CREATE INDEX registrations_option_idx ON registrations (option_id);
CREATE INDEX presentations_room_idx ON presentations (room_id);
CREATE INDEX application_requirements_requirement_idx ON speaker_application_requirements (requirement_id);

CREATE VIEW v_registration_details AS
SELECT r.*, o.conference_id, o.mode
FROM registrations r JOIN registration_options o ON o.id = r.option_id;

CREATE VIEW v_speaker_application_details AS
SELECT a.*, r.conference_id, r.person_id AS speaker_id
FROM speaker_applications a JOIN v_registration_details r ON r.id = a.registration_id;

CREATE VIEW v_conference_details AS
SELECT c.*, q.topic, q.venue_id
FROM conferences c JOIN conference_requests q ON q.id = c.request_id;

CREATE VIEW v_presentation_details AS
SELECT p.*, a.conference_id, c.venue_id
FROM presentations p
JOIN v_speaker_application_details a ON a.id = p.application_id
JOIN v_conference_details c ON c.id = a.conference_id;

-- Lock the source rows while checking relationships that span several tables.
CREATE FUNCTION check_registration_conference() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    chosen_conference uuid;
BEGIN
    SELECT conference_id INTO chosen_conference FROM registration_options
    WHERE id = NEW.option_id FOR SHARE;
    -- Serialize registrations for the same person even if they choose different options.
    PERFORM 1 FROM persons WHERE id = NEW.person_id FOR NO KEY UPDATE;
    IF EXISTS (
        SELECT 1 FROM v_registration_details
        WHERE person_id = NEW.person_id AND conference_id = chosen_conference AND id <> NEW.id
    ) THEN
        RAISE EXCEPTION 'Person already registered for this conference'
            USING ERRCODE = '23505', CONSTRAINT = 'registrations_conference_id_person_id_key';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER registrations_check_conference
AFTER INSERT OR UPDATE OF option_id, person_id ON registrations
FOR EACH ROW EXECUTE FUNCTION check_registration_conference();

CREATE FUNCTION check_conference_venue() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM conference_requests WHERE id = NEW.request_id AND venue_id IS NOT NULL FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Conference request must specify a venue' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER conferences_check_venue
BEFORE INSERT OR UPDATE OF request_id ON conferences
FOR EACH ROW EXECUTE FUNCTION check_conference_venue();

CREATE FUNCTION check_application_requirement() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM v_speaker_application_details a
    JOIN speaker_requirements s ON s.conference_id = a.conference_id
    WHERE a.id = NEW.application_id AND s.id = NEW.requirement_id FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Requirement belongs to another conference' USING ERRCODE = '23503';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER application_requirements_check_conference
BEFORE INSERT OR UPDATE OF application_id, requirement_id ON speaker_application_requirements
FOR EACH ROW EXECUTE FUNCTION check_application_requirement();

CREATE FUNCTION check_presentation_room() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM v_speaker_application_details a
    JOIN v_conference_details c ON c.id = a.conference_id
    JOIN rooms r ON r.venue_id = c.venue_id
    WHERE a.id = NEW.application_id AND r.id = NEW.room_id FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Room must belong to the conference venue' USING ERRCODE = '23503';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER presentations_check_room
BEFORE INSERT OR UPDATE OF application_id, room_id ON presentations
FOR EACH ROW WHEN (NEW.room_id IS NOT NULL) EXECUTE FUNCTION check_presentation_room();

-- Reparenting a referenced row could invalidate the checks above.
-- Arguments are pairs of referencing tables and their foreign key columns.
CREATE FUNCTION prevent_referenced_move() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    in_use boolean;
BEGIN
    FOR i IN 0..TG_NARGS - 1 BY 2 LOOP
        EXECUTE format('SELECT EXISTS (SELECT 1 FROM %I.%I WHERE %I = $1)',
                       TG_TABLE_SCHEMA, TG_ARGV[i], TG_ARGV[i + 1])
        INTO in_use USING OLD.id;
        IF in_use THEN
            RAISE EXCEPTION 'Cannot move a % row referenced by %', TG_TABLE_NAME, TG_ARGV[i]
                USING ERRCODE = '23503';
        END IF;
    END LOOP;
    RETURN NEW;
END;
$$;

CREATE TRIGGER conference_requests_keep_venue BEFORE UPDATE OF venue_id ON conference_requests
FOR EACH ROW WHEN (OLD.venue_id IS DISTINCT FROM NEW.venue_id)
EXECUTE FUNCTION prevent_referenced_move('conferences', 'request_id');

CREATE TRIGGER conferences_keep_request BEFORE UPDATE OF request_id ON conferences
FOR EACH ROW WHEN (OLD.request_id <> NEW.request_id)
EXECUTE FUNCTION prevent_referenced_move('registration_options', 'conference_id');

CREATE TRIGGER options_keep_terms BEFORE UPDATE OF conference_id, mode ON registration_options
FOR EACH ROW WHEN (OLD.conference_id <> NEW.conference_id OR OLD.mode <> NEW.mode)
EXECUTE FUNCTION prevent_referenced_move('registrations', 'option_id');

CREATE TRIGGER registrations_keep_applicant BEFORE UPDATE OF option_id, person_id ON registrations
FOR EACH ROW WHEN (OLD.option_id <> NEW.option_id OR OLD.person_id <> NEW.person_id)
EXECUTE FUNCTION prevent_referenced_move('speaker_applications', 'registration_id');

CREATE TRIGGER applications_keep_registration BEFORE UPDATE OF registration_id ON speaker_applications
FOR EACH ROW WHEN (OLD.registration_id <> NEW.registration_id)
EXECUTE FUNCTION prevent_referenced_move('presentations', 'application_id',
                                         'speaker_application_requirements', 'application_id');

CREATE TRIGGER requirements_keep_conference BEFORE UPDATE OF conference_id ON speaker_requirements
FOR EACH ROW WHEN (OLD.conference_id <> NEW.conference_id)
EXECUTE FUNCTION prevent_referenced_move('speaker_application_requirements', 'requirement_id');

CREATE TRIGGER rooms_keep_venue BEFORE UPDATE OF venue_id ON rooms
FOR EACH ROW WHEN (OLD.venue_id <> NEW.venue_id)
EXECUTE FUNCTION prevent_referenced_move('presentations', 'room_id');
