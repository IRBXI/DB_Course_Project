SELECT conference_id, name, starts_on, ends_on, venue, city, registered, confirmed, scheduled
FROM v_conference_overview WHERE conference_id = %(conference_id)s
LIMIT %(limit)s OFFSET %(offset)s
