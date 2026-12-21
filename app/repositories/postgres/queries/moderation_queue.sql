SELECT application_id, topic, status, created_at, last_decision, decided_at,
       %(as_of)s::timestamptz - created_at AS wait_time
FROM v_moderation_queue
WHERE conference_id = %(conference_id)s
  AND created_at >= %(start)s::date::timestamp AT TIME ZONE 'UTC'
  AND created_at < %(end)s::date::timestamp AT TIME ZONE 'UTC'
  AND created_at <= %(as_of)s::timestamptz
ORDER BY created_at, application_id LIMIT %(limit)s OFFSET %(offset)s
