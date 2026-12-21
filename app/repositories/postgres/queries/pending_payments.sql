SELECT r.id AS registration_id, r.registered_at, p.amount_minor, p.currency,
       latest.status AS last_event_status, latest.received_at
FROM v_registration_details r JOIN payments p ON p.registration_id = r.id
LEFT JOIN LATERAL (
    SELECT e.status, e.received_at FROM payment_events e WHERE e.registration_id = r.id
    ORDER BY e.received_at DESC, e.event_id DESC LIMIT 1
) latest ON true
WHERE r.conference_id = %(conference_id)s AND r.status = 'awaiting_payment' AND p.status = 'pending'
  AND r.registered_at >= %(start)s::date::timestamp AT TIME ZONE 'UTC'
  AND r.registered_at < %(end)s::date::timestamp AT TIME ZONE 'UTC'
  AND r.registered_at <= %(as_of)s::timestamptz - make_interval(hours => %(waiting_hours)s)
ORDER BY r.registered_at, r.id LIMIT %(limit)s OFFSET %(offset)s
