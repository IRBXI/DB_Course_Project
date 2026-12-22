INSERT INTO countries (id, name)
VALUES ('44444444-0000-4000-8000-000000000001', 'Russia')
ON CONFLICT (name) DO NOTHING;

INSERT INTO regions (id, country_id, name)
SELECT '44444444-0000-4000-8000-000000000002', id, 'Moscow' FROM countries
WHERE name = 'Russia'
ON CONFLICT (country_id, name) DO NOTHING;

INSERT INTO cities (id, region_id, name)
SELECT '44444444-0000-4000-8000-000000000003', r.id, 'Moscow'
FROM regions r JOIN countries c ON c.id = r.country_id
WHERE c.name = 'Russia' AND r.name = 'Moscow'
ON CONFLICT (region_id, name) DO NOTHING;

INSERT INTO venues (id, city_id, name, capacity)
SELECT '44444444-0000-4000-8000-000000000004', ci.id, 'Conference Hall', 150
FROM cities ci JOIN regions r ON r.id = ci.region_id JOIN countries c ON c.id = r.country_id
WHERE c.name = 'Russia' AND r.name = 'Moscow' AND ci.name = 'Moscow'
ON CONFLICT (city_id, name) DO NOTHING;

INSERT INTO rooms (id, venue_id, name, capacity)
SELECT '44444444-0000-4000-8000-000000000005', v.id, 'Main Room', 100
FROM venues v JOIN cities ci ON ci.id = v.city_id JOIN regions r ON r.id = ci.region_id
JOIN countries c ON c.id = r.country_id
WHERE c.name = 'Russia' AND r.name = 'Moscow' AND ci.name = 'Moscow' AND v.name = 'Conference Hall'
ON CONFLICT (venue_id, name) DO NOTHING;
