WITH calendar AS (
    SELECT day::date AS payment_day FROM generate_series(
        %(start)s::date::timestamp, (%(end)s::date - 1)::timestamp, interval '1 day'
    ) AS day
), currencies AS (
    SELECT currency FROM registration_options WHERE conference_id = %(conference_id)s AND mode = 'paid'
    UNION SELECT currency FROM mv_payment_daily WHERE conference_id = %(conference_id)s
), daily AS (
    SELECT day.payment_day, currency.currency, coalesce(mv.payment_count, 0) AS payment_count,
           coalesce(mv.amount_minor, 0) AS amount_minor
    FROM calendar day CROSS JOIN currencies currency
    LEFT JOIN mv_payment_daily mv ON mv.conference_id = %(conference_id)s
        AND mv.payment_day = day.payment_day AND mv.currency = currency.currency
)
SELECT *, amount_minor - lag(amount_minor) OVER w AS change_from_previous_day,
       sum(amount_minor) OVER w AS cumulative_amount_minor
FROM daily WINDOW w AS (PARTITION BY currency ORDER BY payment_day)
ORDER BY payment_day, currency LIMIT %(limit)s OFFSET %(offset)s
