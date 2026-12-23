ALTER TABLE conference_requests DROP COLUMN city_id;
ALTER TABLE venues DROP CONSTRAINT venues_id_city_id_key;
