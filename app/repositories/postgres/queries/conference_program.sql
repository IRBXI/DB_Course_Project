SELECT p.id AS presentation_id, p.title, room.name AS room, p.starts_at, p.ends_at,
       coalesce(speakers.names, ARRAY[]::text[]) AS speakers
FROM v_presentation_details p JOIN rooms room ON room.id = p.room_id
LEFT JOIN LATERAL (
    SELECT array_agg(person.display_name ORDER BY person.display_name, person.id) AS names
    FROM presentation_speakers x JOIN persons person ON person.id = x.person_id
    WHERE x.presentation_id = p.id
) speakers ON true
WHERE p.conference_id = %(conference_id)s AND p.room_id IS NOT NULL
  AND p.starts_at >= %(start)s::date::timestamp AT TIME ZONE 'UTC'
  AND p.starts_at < %(end)s::date::timestamp AT TIME ZONE 'UTC'
ORDER BY p.starts_at, p.id LIMIT %(limit)s OFFSET %(offset)s
