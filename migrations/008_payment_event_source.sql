ALTER TABLE payment_events
    ADD COLUMN source text;

-- Preserve unrecognized legacy identifiers as distinct sources.
UPDATE
    payment_events e
SET
    source = CASE WHEN event_id = 'manual-' || p.id THEN
        'manual'
    WHEN event_id = 'demo-' || p.id THEN
        'demo'
    WHEN event_id ~ '-event-[0-9]+$' THEN
        'seed'
    ELSE
        'legacy-' || event_id
    END
FROM
    payments p
WHERE
    p.registration_id = e.registration_id;

-- payments.registration_id uniquely identifies a payment.
ALTER TABLE payment_events
    ALTER COLUMN event_id TYPE uuid
    USING gen_random_uuid (),
    ALTER COLUMN event_id SET DEFAULT gen_random_uuid (),
    ALTER COLUMN source SET NOT NULL,
    ADD CONSTRAINT payment_events_source_registration_key UNIQUE (source, registration_id);

-- Only the two authorized entry points below may call this helper.
CREATE OR REPLACE FUNCTION settle_payment (p_registration uuid, p_source text)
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
            INSERT INTO payment_events (source, registration_id, status, confirmed_at)
                VALUES (p_source, p_registration, 'confirmed', receipt.confirmed_at);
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

