CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;

SELECT
    set_config('search_path', format('%I, pg_catalog, pg_temp', current_schema()), TRUE);

-- These checks lock rows across tables with different application write privileges.
ALTER FUNCTION check_registration_conference () SECURITY DEFINER SET search_path FROM CURRENT;

ALTER FUNCTION check_conference_venue () SECURITY DEFINER SET search_path FROM CURRENT;

ALTER FUNCTION check_application_requirement () SECURITY DEFINER SET search_path FROM CURRENT;

ALTER FUNCTION check_presentation_room () SECURITY DEFINER SET search_path FROM CURRENT;

ALTER TABLE conference_requests
    ADD COLUMN archived_at timestamptz;

INSERT INTO roles (code, name)
    VALUES ('catalog_admin', 'Администратор справочников');

CREATE TABLE business_audit (
    id bigint GENERATED ALWAYS AS IDENTITY CONSTRAINT business_audit_pkey PRIMARY KEY,
    entity text NOT NULL CONSTRAINT business_audit_entity_check CHECK (entity IN ('registrations', 'payments')),
    entity_id uuid NOT NULL,
    operation text NOT NULL CONSTRAINT business_audit_operation_check CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE')),
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    before_data jsonb,
    after_data jsonb
);

CREATE INDEX business_audit_entity_idx ON business_audit (entity, entity_id, id);

CREATE FUNCTION audit_business_change ()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path FROM CURRENT
    AS $$
BEGIN
    -- Keep free-form registration notes out of the audit log.
    INSERT INTO business_audit (entity, entity_id, operation, before_data, after_data)
    VALUES (TG_TABLE_NAME, COALESCE(NEW.id, OLD.id), TG_OP,
            to_jsonb(OLD) - 'note', to_jsonb(NEW) - 'note');
    RETURN NULL;
END;
$$;

CREATE FUNCTION registration_lifecycle ()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path FROM CURRENT
    AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.status = OLD.status THEN
            RETURN NULL;
        END IF;
        IF NOT ((OLD.status = 'awaiting_payment' AND NEW.status IN ('confirmed', 'payment_failed')) OR (OLD.status = 'competitive_review' AND NEW.status IN ('confirmed', 'cancelled')) OR (OLD.status = 'confirmed' AND (
    SELECT
        mode
    FROM
        registration_options
    WHERE
        id = OLD.option_id) <> 'paid' AND NEW.status = 'cancelled')) THEN
            RAISE EXCEPTION
                USING ERRCODE = 'P1001', MESSAGE = 'Registration transition is unavailable.';
            END IF;
        END IF;
        INSERT INTO registration_history (registration_id, status, recorded_at)
            VALUES (NEW.id, NEW.status, CASE WHEN TG_OP = 'INSERT' THEN
                    coalesce(NEW.registered_at, now())
                ELSE
                    now()
                END);
        RETURN NULL;
END;
$$;

CREATE TRIGGER registrations_lifecycle
    AFTER INSERT OR UPDATE OF status ON registrations
    FOR EACH ROW
    EXECUTE FUNCTION registration_lifecycle ();

CREATE TRIGGER registrations_audit
    AFTER INSERT OR UPDATE OR DELETE ON registrations
    FOR EACH ROW
    EXECUTE FUNCTION audit_business_change ();

CREATE TRIGGER payments_audit
    AFTER INSERT OR UPDATE OR DELETE ON payments
    FOR EACH ROW
    EXECUTE FUNCTION audit_business_change ();

CREATE FUNCTION guard_presentation_schedule ()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path FROM CURRENT
    AS $$
DECLARE
    conference conferences%ROWTYPE;
    previous_room uuid;
BEGIN
    IF NEW.room_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT
        c.* INTO conference
    FROM
        conferences c
        JOIN v_speaker_application_details a ON a.conference_id = c.id
    WHERE
        a.id = NEW.application_id
    FOR UPDATE
        OF c;
    IF NOT FOUND THEN
        RAISE EXCEPTION
            USING ERRCODE = '23503', MESSAGE = 'The presentation needs a registered application.';
        END IF;
        IF TG_OP = 'UPDATE' THEN
            previous_room := OLD.room_id;
        END IF;
        -- Serialize concurrent writes of the same room before both reach the GiST check.
        -- Lock old and new rooms in a fixed order when moving a presentation.
        PERFORM
            1
        FROM
            rooms r
        WHERE
            r.id = NEW.room_id
            OR r.id = previous_room
        ORDER BY
            r.id
        FOR NO KEY UPDATE;
        IF conference.status <> 'published' THEN
            RAISE EXCEPTION
                USING ERRCODE = 'P1001', MESSAGE = 'Only published conferences can be scheduled.';
            END IF;
            IF NOT EXISTS (
                SELECT
                    1
                FROM
                    speaker_applications a
                WHERE
                    a.id = NEW.application_id
                    AND a.status = 'accepted') THEN
            RAISE EXCEPTION
                USING ERRCODE = 'P1001', MESSAGE = 'Only accepted presentations can be scheduled.';
            END IF;
            IF NEW.starts_at < conference.starts_at OR NEW.ends_at > conference.ends_at THEN
                RAISE EXCEPTION
                    USING ERRCODE = 'P1002', MESSAGE = 'The presentation must fall within the conference interval.';
                END IF;
                RETURN NEW;
END;
$$;

CREATE FUNCTION guard_conference_schedule ()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path FROM CURRENT
    AS $$
BEGIN
    IF EXISTS (
        SELECT
            1
        FROM
            v_presentation_details p
        WHERE
            p.conference_id = NEW.id
            AND p.room_id IS NOT NULL
            AND (p.starts_at < NEW.starts_at
                OR p.ends_at > NEW.ends_at)) THEN
    RAISE EXCEPTION
        USING ERRCODE = 'P1001', MESSAGE = 'The interval would exclude a scheduled presentation.';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER presentation_schedule_guard
    BEFORE INSERT OR UPDATE OF room_id,
    starts_at,
    ends_at,
    application_id ON presentations
    FOR EACH ROW
    EXECUTE FUNCTION guard_presentation_schedule ();

CREATE TRIGGER conference_schedule_guard
    BEFORE UPDATE OF starts_at,
    ends_at ON conferences
    FOR EACH ROW
    EXECUTE FUNCTION guard_conference_schedule ();

ALTER TABLE presentations
    ADD CONSTRAINT presentations_room_overlap
    EXCLUDE USING gist (room_id public.gist_uuid_ops WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
WHERE (room_id IS NOT NULL);

CREATE FUNCTION register_participant (p_person uuid, p_conference uuid, p_option uuid, p_note text)
    RETURNS v_registration_details
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path FROM CURRENT
    AS $$
DECLARE
    c_status text;
    chosen registration_options%ROWTYPE;
    registration_id uuid;
BEGIN
    SELECT
        c.status INTO c_status
    FROM
        conferences c
    WHERE
        c.id = p_conference FOR SHARE;
    IF NOT FOUND OR c_status <> 'published' THEN
        RAISE EXCEPTION
            USING ERRCODE = 'P0002', MESSAGE = 'Published conference not found.';
        END IF;
        SELECT
            * INTO chosen
        FROM
            registration_options o
        WHERE
            o.id = p_option
            AND o.conference_id = p_conference FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION
                USING ERRCODE = 'P0002', MESSAGE = 'Registration option not found for this conference.';
            END IF;
            INSERT INTO registrations (person_id, option_id, status, note)
                VALUES (p_person, p_option, (
                        CASE chosen.mode
                        WHEN 'free' THEN
                            'confirmed'
                        WHEN 'paid' THEN
                            'awaiting_payment'
                        ELSE
                            'competitive_review'
                        END)::registration_status, p_note)
            RETURNING
                id INTO registration_id;
            INSERT INTO role_assignments (person_id, role, conference_id)
                VALUES (p_person, 'attendee', p_conference)
            ON CONFLICT
                DO NOTHING;
            IF NOT EXISTS (
                SELECT
                    1
                FROM
                    role_assignments
                WHERE
                    person_id = p_person
                    AND ROLE = 'attendee'
                    AND conference_id = p_conference
                    AND status = 'active') THEN
            RAISE EXCEPTION
                USING ERRCODE = 'P1003', MESSAGE = 'An active attendee assignment is required.';
            END IF;
            IF chosen.mode = 'paid' THEN
                INSERT INTO payments (registration_id, amount_minor, currency, status)
                    VALUES (registration_id, chosen.amount_minor, chosen.currency, 'pending');
            END IF;
            RETURN (
                SELECT
                    r
                FROM
                    v_registration_details r
                WHERE
                    r.id = registration_id);
END;
$$;

CREATE FUNCTION confirm_payment (p_registration uuid, p_actor uuid)
    RETURNS payments
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path FROM CURRENT
    AS $$
DECLARE
    receipt payments%ROWTYPE;
BEGIN
    PERFORM
        1
    FROM
        v_registration_details r
        JOIN role_assignments a ON a.conference_id = r.conference_id
    WHERE
        r.id = p_registration
        AND a.person_id = p_actor
        AND a.role = 'organizer'
        AND a.status = 'active' FOR SHARE OF a;
    IF NOT FOUND THEN
        RAISE EXCEPTION
            USING ERRCODE = 'P1003', MESSAGE = 'Conference organizer required.';
        END IF;
        SELECT
            * INTO receipt
        FROM
            payments
        WHERE
            registration_id = p_registration
        FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION
                USING ERRCODE = 'P0002', MESSAGE = 'Payment not found.';
            ELSIF receipt.status = 'confirmed' THEN
                RETURN receipt;
            ELSIF receipt.status <> 'pending' THEN
                RAISE EXCEPTION
                    USING ERRCODE = 'P1001', MESSAGE = 'Payment cannot be confirmed.';
                END IF;
                UPDATE
                    payments
                SET
                    status = 'confirmed',
                    confirmed_at = now()
                WHERE
                    id = receipt.id
                RETURNING
                    * INTO receipt;
                INSERT INTO payment_events (event_id, registration_id, status, confirmed_at)
                    VALUES ('manual-' || receipt.id, p_registration, 'confirmed', receipt.confirmed_at);
                UPDATE
                    registrations
                SET
                    status = 'confirmed'
                WHERE
                    id = p_registration
                    AND status = 'awaiting_payment';
                IF NOT FOUND THEN
                    RAISE EXCEPTION
                        USING ERRCODE = 'P1001', MESSAGE = 'Registration is not awaiting payment.';
                    END IF;
                    RETURN receipt;
END;
$$;

CREATE FUNCTION cancel_participation (p_person uuid, p_registration uuid)
    RETURNS v_registration_details
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path FROM CURRENT
    AS $$
BEGIN
    PERFORM
        1
    FROM
        registrations
    WHERE
        id = p_registration
        AND person_id = p_person
    FOR UPDATE;
    UPDATE
        registrations r
    SET
        status = 'cancelled'
    FROM
        registration_options o
    WHERE
        r.id = p_registration
        AND r.person_id = p_person
        AND o.id = r.option_id
        AND ((o.mode = 'free'
                AND r.status = 'confirmed')
            OR r.status = 'competitive_review')
        AND NOT EXISTS (
            SELECT
                1
            FROM
                speaker_applications a
            WHERE
                a.registration_id = r.id);
    IF NOT FOUND THEN
        RAISE EXCEPTION
            USING ERRCODE = 'P1001', MESSAGE = 'This registration cannot be cancelled.';
        END IF;
        RETURN (
            SELECT
                r
            FROM
                v_registration_details r
            WHERE
                r.id = p_registration);
END;
$$;

REVOKE ALL ON FUNCTION audit_business_change (), registration_lifecycle (), guard_presentation_schedule (), guard_conference_schedule (), register_participant (uuid, uuid, uuid, text), confirm_payment (uuid, uuid), cancel_participation (uuid, uuid) FROM PUBLIC;

CREATE FUNCTION guard_speaker_registration ()
    RETURNS TRIGGER
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path FROM CURRENT
    AS $$
DECLARE
    current_status text;
BEGIN
    SELECT
        status INTO current_status
    FROM
        registrations
    WHERE
        id = NEW.registration_id
    FOR UPDATE;
    IF current_status = 'cancelled' THEN
        RAISE EXCEPTION
            USING ERRCODE = 'P1001', MESSAGE = 'The registration has been cancelled.';
        END IF;
        RETURN NEW;
END;
$$;

CREATE TRIGGER speaker_registration_guard
    BEFORE INSERT OR UPDATE OF registration_id ON speaker_applications
    FOR EACH ROW
    EXECUTE FUNCTION guard_speaker_registration ();

REVOKE ALL ON FUNCTION guard_speaker_registration () FROM PUBLIC;

