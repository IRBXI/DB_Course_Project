CREATE VIEW v_conference_overview AS
SELECT
    c.id AS conference_id,
    c.name,
    (c.starts_at AT TIME ZONE 'UTC')::date AS starts_on,
    (c.ends_at AT TIME ZONE 'UTC')::date AS ends_on,
    v.name AS venue,
    ci.name AS city,
    coalesce(r.registered, 0) AS registered,
    coalesce(r.confirmed, 0) AS confirmed,
    coalesce(p.scheduled, 0) AS scheduled
FROM
    v_conference_details c
    JOIN venues v ON v.id = c.venue_id
    JOIN cities ci ON ci.id = v.city_id
    LEFT JOIN LATERAL (
        SELECT
            count(*) FILTER (WHERE status <> 'cancelled') AS registered,
            count(*) FILTER (WHERE status = 'confirmed') AS confirmed
        FROM
            v_registration_details r
        WHERE
            r.conference_id = c.id) r ON TRUE
    LEFT JOIN LATERAL (
        SELECT
            count(*) AS scheduled
        FROM
            v_presentation_details p
        WHERE
            p.conference_id = c.id
            AND p.room_id IS NOT NULL) p ON TRUE
WHERE
    c.status = 'published';

CREATE VIEW v_moderation_queue AS
SELECT
    a.id AS application_id,
    a.conference_id,
    a.topic,
    a.status,
    a.created_at,
    latest.decision AS last_decision,
    latest.decided_at
FROM
    v_speaker_application_details a
    LEFT JOIN LATERAL (
        SELECT
            m.decision,
            m.decided_at
        FROM
            moderation_decisions m
        WHERE
            m.application_id = a.id
        ORDER BY
            m.decided_at DESC,
            m.id DESC
        LIMIT 1) latest ON TRUE
WHERE
    a.status IN ('submitted', 'revision');

CREATE MATERIALIZED VIEW mv_payment_daily AS
SELECT
    r.conference_id,
    (p.confirmed_at AT TIME ZONE 'UTC')::date AS payment_day,
    p.currency,
    count(*) AS payment_count,
    sum(p.amount_minor) AS amount_minor
FROM
    payments p
    JOIN v_registration_details r ON r.id = p.registration_id
WHERE
    p.status = 'confirmed'
    AND p.confirmed_at IS NOT NULL
GROUP BY
    r.conference_id,
    (p.confirmed_at AT TIME ZONE 'UTC')::date,
    p.currency;

CREATE UNIQUE INDEX mv_payment_daily_key ON mv_payment_daily (conference_id, payment_day, currency);

CREATE TABLE report_refreshes (
    name text CONSTRAINT report_refreshes_pkey PRIMARY KEY,
    refreshed_at timestamptz NOT NULL
);

INSERT INTO report_refreshes
    VALUES ('mv_payment_daily', clock_timestamp());
