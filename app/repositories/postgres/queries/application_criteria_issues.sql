SELECT a.id AS application_id, a.topic,
       ARRAY(SELECT q.requirement_id FROM speaker_application_requirements q
             WHERE q.application_id = a.id AND q.passed IS FALSE ORDER BY q.requirement_id) AS failed_criteria,
       ARRAY(SELECT r.id FROM speaker_requirements r WHERE r.conference_id = a.conference_id
             AND NOT EXISTS (SELECT 1 FROM speaker_application_requirements q
                 WHERE q.application_id = a.id AND q.requirement_id = r.id AND q.passed IS NOT NULL)
             ORDER BY r.id) AS unchecked_criteria
FROM v_speaker_application_details a
WHERE a.conference_id = %(conference_id)s AND a.status = 'submitted'
  AND a.created_at >= %(start)s::date::timestamp AT TIME ZONE 'UTC'
  AND a.created_at < %(end)s::date::timestamp AT TIME ZONE 'UTC'
  AND (
    EXISTS (SELECT 1 FROM speaker_application_requirements q WHERE q.application_id = a.id AND q.passed IS FALSE)
    OR EXISTS (SELECT 1 FROM speaker_requirements r WHERE r.conference_id = a.conference_id
      AND NOT EXISTS (SELECT 1 FROM speaker_application_requirements q
       WHERE q.application_id = a.id AND q.requirement_id = r.id AND q.passed IS NOT NULL))
  )
ORDER BY a.created_at, a.id LIMIT %(limit)s OFFSET %(offset)s
