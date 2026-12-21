WITH activity AS (
    SELECT s.person_id, count(DISTINCT p.id) AS talk_count
    FROM v_presentation_details p JOIN presentation_speakers s ON s.presentation_id = p.id
    WHERE p.conference_id = %(conference_id)s AND p.room_id IS NOT NULL
      AND p.starts_at >= %(start)s::date::timestamp AT TIME ZONE 'UTC'
      AND p.starts_at < %(end)s::date::timestamp AT TIME ZONE 'UTC'
    GROUP BY s.person_id HAVING count(DISTINCT p.id) >= 2
)
SELECT person.id AS person_id, person.display_name, a.talk_count,
       rank() OVER (ORDER BY a.talk_count DESC) AS position
FROM activity a JOIN persons person ON person.id = a.person_id
ORDER BY position, person.id LIMIT %(limit)s OFFSET %(offset)s
