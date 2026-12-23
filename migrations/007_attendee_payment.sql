-- Only the two authorized entry points below may call this helper.
CREATE FUNCTION settle_payment (p_registration uuid, p_source text)
    RETURNS payments
    LANGUAGE plpgsql
    SET search_path FROM CURRENT
    AS $$
DECLARE
    receipt payments%ROWTYPE;
BEGIN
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
                VALUES (p_source || '-' || receipt.id, p_registration, 'confirmed', receipt.confirmed_at);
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

CREATE OR REPLACE FUNCTION confirm_payment (p_registration uuid, p_actor uuid)
    RETURNS payments
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path FROM CURRENT
    AS $$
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
        RETURN settle_payment (p_registration, 'manual');
END;
$$;

CREATE FUNCTION pay_registration (p_registration uuid, p_actor uuid)
    RETURNS payments
    LANGUAGE plpgsql
    SECURITY DEFINER
    SET search_path FROM CURRENT
    AS $$
BEGIN
    PERFORM
        1
    FROM
        registrations r
        JOIN registration_options o ON o.id = r.option_id
        JOIN role_assignments a ON a.conference_id = o.conference_id
            AND a.person_id = r.person_id
    WHERE
        r.id = p_registration
        AND r.person_id = p_actor
        AND a.role = 'attendee'
        AND a.status = 'active' FOR SHARE OF a;
    IF NOT FOUND THEN
        RAISE EXCEPTION
            USING ERRCODE = 'P1003', MESSAGE = 'Оплатить можно только свою регистрацию.';
        END IF;
        RETURN settle_payment (p_registration, 'demo');
END;
$$;

REVOKE ALL ON FUNCTION settle_payment (uuid, text), pay_registration (uuid, uuid) FROM PUBLIC;

