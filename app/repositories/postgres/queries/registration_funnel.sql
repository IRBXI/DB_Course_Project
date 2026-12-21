WITH calendar AS (
    SELECT day::date AS cohort_day FROM generate_series(
        %(start)s::date::timestamp, (%(end)s::date - 1)::timestamp, interval '1 day'
    ) AS day
), cohort AS (
    SELECT r.id, (r.registered_at AT TIME ZONE 'UTC')::date AS cohort_day, r.status, r.mode
    FROM v_registration_details r WHERE r.conference_id = %(conference_id)s
      AND r.registered_at >= %(start)s::date::timestamp AT TIME ZONE 'UTC'
      AND r.registered_at < %(end)s::date::timestamp AT TIME ZONE 'UTC'
), counts AS (
    SELECT cohort_day, count(*) AS registrations,
        count(*) FILTER (WHERE cohort.status = 'confirmed') AS confirmed,
        count(*) FILTER (WHERE mode = 'paid') AS paid_segment,
        count(*) FILTER (WHERE payment.status = 'confirmed') AS paid_confirmed,
        count(*) FILTER (WHERE application.status <> 'draft') AS speaker_submissions,
        count(*) FILTER (WHERE application.status = 'accepted') AS accepted_speakers
    FROM cohort
    LEFT JOIN payments payment ON payment.registration_id = cohort.id
    LEFT JOIN speaker_applications application ON application.registration_id = cohort.id
    GROUP BY cohort_day
), daily AS (
    SELECT calendar.cohort_day, coalesce(registrations, 0) AS registrations,
           coalesce(confirmed, 0) AS confirmed, coalesce(paid_segment, 0) AS paid_segment,
           coalesce(paid_confirmed, 0) AS paid_confirmed,
           coalesce(speaker_submissions, 0) AS speaker_submissions,
           coalesce(accepted_speakers, 0) AS accepted_speakers
    FROM calendar LEFT JOIN counts USING (cohort_day)
)
SELECT *, round(confirmed::numeric / nullif(registrations, 0), 4) AS registration_rate,
       round(paid_confirmed::numeric / nullif(paid_segment, 0), 4) AS payment_rate,
       round(accepted_speakers::numeric / nullif(speaker_submissions, 0), 4) AS speaker_acceptance_rate,
       sum(registrations) OVER (ORDER BY cohort_day) AS cumulative_registrations
FROM daily ORDER BY cohort_day LIMIT %(limit)s OFFSET %(offset)s
