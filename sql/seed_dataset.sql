-- seed_parameters is a one-row temporary table supplied by the CLI.
CREATE TEMP TABLE seed_conferences ON COMMIT DROP AS
SELECT n, md5(namespace || ':conference:' || n)::uuid AS id,
       md5(namespace || ':request:' || n)::uuid AS request_id,
       md5(namespace || ':organizer')::uuid AS organizer_id,
       md5(namespace || ':chair')::uuid AS chair_id,
       (base_date + (n - conference_count / 2) * 4)::date AS starts_on,
       (base_date + (n - conference_count / 2) * 4 + 2)::date AS ends_on,
       1 + ((n - 1) % 4) AS venue_number,
       (CASE WHEN n > 2 AND n % 23 = 0 THEN 'cancelled'
             WHEN n > 2 AND n % 19 = 0 THEN 'pending' ELSE 'published' END)::conference_status AS status,
       namespace, profile, seed
FROM seed_parameters, LATERAL generate_series(1, conference_count) n;

INSERT INTO persons (id, email, display_name, password_hash, first_name, last_name)
SELECT md5(namespace || ':' || role)::uuid, role || '@' || namespace || '.example.test',
       CASE role WHEN 'organizer' THEN 'Мария Волкова' WHEN 'chair' THEN 'Алексей Петров'
                 ELSE 'Анна Соколова' END, password_hash,
       CASE role WHEN 'organizer' THEN 'Мария' WHEN 'chair' THEN 'Алексей' ELSE 'Анна' END,
       CASE role WHEN 'organizer' THEN 'Волкова' WHEN 'chair' THEN 'Петров' ELSE 'Соколова' END
FROM seed_parameters CROSS JOIN (VALUES ('organizer'), ('chair'), ('catalog_admin')) AS roles(role);
INSERT INTO person_roles
SELECT md5(namespace || ':' || role)::uuid, role FROM seed_parameters
CROSS JOIN (VALUES ('organizer'), ('chair'), ('catalog_admin')) AS roles(role);

INSERT INTO countries VALUES ('98b36490-ac3d-415e-95e3-1caa91c5170e', 'Russia')
ON CONFLICT (name) DO NOTHING;
INSERT INTO regions (id, country_id, name)
SELECT md5('coursework-region:' || r.name)::uuid, co.id, r.name
FROM countries co CROSS JOIN (VALUES ('Новосибирская область'), ('Татарстан'), ('Санкт-Петербург'), ('Москва')) r(name)
WHERE co.name = 'Russia' ON CONFLICT (country_id, name) DO NOTHING;
CREATE TEMP TABLE seed_venues ON COMMIT DROP AS
SELECT n, namespace, md5(namespace || ':venue:' || n)::uuid AS id,
       md5('coursework-region:' || r.name)::uuid AS region_id, r.name AS region, city
FROM seed_parameters CROSS JOIN (VALUES
    (1, 'Новосибирская область', 'Новосибирск'), (2, 'Татарстан', 'Казань'),
    (3, 'Санкт-Петербург', 'Санкт-Петербург'), (4, 'Москва', 'Москва')
) r(n, name, city);
INSERT INTO cities (id, region_id, name)
SELECT md5('coursework-city:' || v.city)::uuid, r.id, v.city
FROM seed_venues v JOIN regions r ON r.name = v.region
JOIN countries co ON co.id = r.country_id AND co.name = 'Russia'
ON CONFLICT (region_id, name) DO NOTHING;
INSERT INTO venues (id, city_id, name, capacity, street, house)
SELECT v.id, ci.id, 'Конгресс-холл ' || v.city || ' [' || v.namespace || ']', 240,
       'Университетская', (4 + v.n)::text
FROM seed_venues v JOIN regions r ON r.name = v.region
JOIN countries co ON co.id = r.country_id AND co.name = 'Russia'
JOIN cities ci ON ci.region_id = r.id AND ci.name = v.city;
INSERT INTO rooms (id, venue_id, name, capacity)
SELECT md5(namespace || ':room:' || v.n || ':' || r)::uuid, v.id, 'Зал ' || r, 60
FROM seed_venues v CROSS JOIN generate_series(1, 4) r;

INSERT INTO conference_requests
    (id, organizer_id, topic, starts_at, ends_at, requirements, min_capacity, city_id, venue_id, status,
     chair_comment, supporting_document, created_at, submitted_at)
SELECT request_id, organizer_id, (ARRAY['Аналитика данных', 'Инженерия ПО', 'Образовательные системы',
       'Прикладная математика', 'Городские технологии'])[1 + c.n % 5] || ' #' || c.n,
       starts_on::timestamp, ends_on + time '23:59:59.999999',
       'Доклады и дискуссии', 50, venue.city_id, v.id, 'approved', 'Свободна площадка',
       'proposal-' || c.n || '.pdf', starts_on::timestamp - interval '100 days',
       starts_on::timestamp - interval '95 days'
FROM seed_conferences c JOIN seed_venues v ON v.n = c.venue_number
JOIN venues venue ON venue.id = v.id;
INSERT INTO conference_request_history(request_id, actor_id, status, chair_comment, recorded_at)
SELECT request_id, organizer_id, 'submitted'::conference_request_status, NULL, starts_on::timestamp - interval '95 days' FROM seed_conferences
UNION ALL
SELECT request_id, chair_id, 'approved', 'Согласовано', starts_on::timestamp - interval '90 days'
FROM seed_conferences;
INSERT INTO conferences (id, request_id, name, starts_at, ends_at, status)
SELECT c.id, c.request_id, r.topic,
       c.starts_on::timestamp + interval '08:00', c.ends_on::timestamp + interval '19:00',
       c.status
FROM seed_conferences c JOIN conference_requests r ON r.id = c.request_id;
INSERT INTO conference_history (conference_id, actor_id, status, recorded_at)
SELECT id, organizer_id, 'published', starts_on::timestamp - interval '85 days' FROM seed_conferences
UNION ALL
SELECT id, organizer_id, status, starts_on::timestamp - interval '40 days' FROM seed_conferences
WHERE status <> 'published';
INSERT INTO role_assignments (person_id, role, conference_id, assigned_at)
SELECT organizer_id, 'organizer', id, starts_on::timestamp - interval '85 days' FROM seed_conferences
UNION ALL
SELECT chair_id, 'chair', id, starts_on::timestamp - interval '85 days' FROM seed_conferences;

INSERT INTO registration_options(id, conference_id, mode, amount_minor, currency, name)
SELECT md5(namespace || ':option:' || n || ':' || mode)::uuid, id, mode::participation_mode,
       CASE WHEN mode = 'paid' THEN CASE WHEN n % 5 = 0 THEN 4500 ELSE 180000 END ELSE 0 END,
       CASE WHEN n % 5 = 0 AND mode = 'paid' THEN 'USD' ELSE 'RUB' END, name
FROM seed_conferences CROSS JOIN (VALUES ('free', 'Стандарт'), ('paid', 'Расширенное участие'),
    ('competitive', 'Конкурсная квота')) o(mode, name);
INSERT INTO speaker_requirements(id, conference_id, criterion, description, materials_required)
SELECT md5(namespace || ':criterion:' || n || ':' || criterion)::uuid, id, criterion, description, required
FROM seed_conferences CROSS JOIN (VALUES ('materials', 'Презентация в PDF', true),
    ('relevance', 'Соответствие теме секции', false)) r(criterion, description, required);

CREATE TEMP TABLE seed_registrations ON COMMIT DROP AS
WITH people AS (
    SELECT n AS person_number, p.namespace, p.password_hash, p.base_date,
           CASE WHEN n <= p.row_count * 15 / 100 THEN 1
                WHEN n <= p.row_count * 20 / 100 THEN 2
                ELSE 3 + mod(n + p.seed, p.conference_count - 2) END AS conference_number,
           (CASE WHEN n % 10 <= 3 THEN 'paid'
                 WHEN n % 10 <= 5 THEN 'competitive' ELSE 'free' END)::participation_mode AS mode
    FROM seed_parameters p, LATERAL generate_series(1, p.row_count) n
)
SELECT people.*, c.id AS conference_id, c.starts_on, c.ends_on,
       md5(people.namespace || ':person:' || person_number)::uuid AS person_id,
       md5(people.namespace || ':registration:' || person_number)::uuid AS id,
       md5(people.namespace || ':option:' || c.n || ':' || mode)::uuid AS option_id,
       c.starts_on::timestamp - make_interval(days => 7 + person_number % 62)
            + make_interval(hours => person_number % 23) AS registered_at,
       (CASE WHEN mode = 'paid' AND person_number % 7 = 0 THEN 'payment_failed'
            WHEN mode = 'paid' AND person_number % 7 IN (1, 2) THEN 'awaiting_payment'
            WHEN mode = 'competitive' AND person_number % 7 <> 4 THEN 'competitive_review'
            ELSE 'confirmed' END)::registration_status AS registration_status
FROM people JOIN seed_conferences c ON c.n = people.conference_number;

INSERT INTO persons(id, email, display_name, password_hash, first_name, last_name)
SELECT person_id, 'attendee' || person_number || '@' || namespace || '.example.test',
       name || ' ' || family || ' ' || person_number, password_hash, name, family
FROM seed_registrations
CROSS JOIN LATERAL (
    SELECT (ARRAY['Саша', 'Валерия', 'Никита', 'Ольга', 'Илья', 'Елена'])[1+person_number%6] AS name,
           (ARRAY['Орлов', 'Ким', 'Воронова', 'Смирнова', 'Соколов', 'Лебедев', 'Кузнецова'])[1+person_number%7] AS family
) n;
INSERT INTO person_roles SELECT person_id, 'attendee' FROM seed_registrations;
INSERT INTO role_assignments (person_id, role, conference_id, assigned_at)
SELECT person_id, 'attendee', conference_id, registered_at FROM seed_registrations;
INSERT INTO registrations (id, person_id, option_id, status, note, registered_at)
SELECT id, person_id, option_id, registration_status, '', registered_at
FROM seed_registrations;
-- Backfill the known synthetic history without replaying external callbacks.
UPDATE registration_history h SET recorded_at = s.registered_at + interval '1 day'
FROM seed_registrations s WHERE h.registration_id = s.id
AND s.mode = 'paid' AND s.registration_status <> 'awaiting_payment';
INSERT INTO registration_history (registration_id, status, recorded_at)
SELECT id, 'awaiting_payment', registered_at FROM seed_registrations
WHERE mode = 'paid' AND registration_status <> 'awaiting_payment';
INSERT INTO payments (id, registration_id, amount_minor, currency, status, confirmed_at)
SELECT md5(s.namespace || ':payment:' || s.person_number)::uuid, s.id, o.amount_minor, o.currency,
       (CASE s.registration_status WHEN 'confirmed' THEN 'confirmed'
             WHEN 'payment_failed' THEN 'failed' ELSE 'pending' END)::payment_status,
       CASE WHEN s.registration_status = 'confirmed' THEN s.registered_at + interval '1 day' END
FROM seed_registrations s JOIN registration_options o ON o.id = s.option_id WHERE s.mode = 'paid';
INSERT INTO payment_events(event_id, registration_id, status, received_at, confirmed_at)
SELECT s.namespace || '-event-' || s.person_number, p.registration_id, p.status::text::payment_event_status,
       s.registered_at + interval '1 day', p.confirmed_at
FROM seed_registrations s JOIN payments p ON p.registration_id = s.id WHERE p.status <> 'pending';

CREATE TEMP TABLE seed_speakers ON COMMIT DROP AS
SELECT s.*, md5(s.namespace || ':speaker:' || s.person_number)::uuid AS application_id,
       md5(s.namespace || ':talk:' || s.person_number)::uuid AS talk_id,
       (CASE s.person_number % 6 WHEN 0 THEN 'accepted' WHEN 1 THEN 'draft'
           WHEN 2 THEN 'submitted' WHEN 3 THEN 'revision' WHEN 4 THEN 'rejected' ELSE 'submitted'
       END)::speaker_application_status AS status,
       CASE WHEN s.person_number % 7 = 0 THEN 'Практика аналитики' ELSE 'Модели и данные' END
           || ' #' || s.person_number AS title
FROM seed_registrations s WHERE s.person_number % 5 = 0;
INSERT INTO person_roles SELECT person_id, 'speaker' FROM seed_speakers;
INSERT INTO role_assignments (person_id, role, conference_id, assigned_at)
SELECT person_id, 'speaker', conference_id, registered_at + interval '2 days' FROM seed_speakers;
INSERT INTO speaker_applications (id, status, registration_id, topic, created_at)
SELECT application_id, status, id, title, registered_at + interval '2 days'
FROM seed_speakers;
INSERT INTO speaker_application_history(application_id, actor_id, status, comment, recorded_at)
SELECT application_id, person_id, 'draft'::speaker_application_status, NULL, registered_at + interval '2 days' FROM seed_speakers
UNION ALL
SELECT application_id, person_id, 'submitted', NULL, registered_at + interval '3 days' FROM seed_speakers
WHERE status <> 'draft'
UNION ALL
SELECT s.application_id, c.organizer_id, s.status, 'Решение программного комитета', s.registered_at + interval '4 days'
FROM seed_speakers s JOIN seed_conferences c ON c.id = s.conference_id
WHERE s.status IN ('accepted', 'rejected', 'revision');
INSERT INTO speaker_application_requirements(application_id, requirement_id, passed)
SELECT s.application_id, r.id, CASE
    WHEN s.status = 'accepted' THEN true WHEN s.status = 'rejected' THEN false
    WHEN s.person_number % 2 = 0 AND r.criterion = 'materials' THEN true END
FROM seed_speakers s JOIN speaker_requirements r ON r.conference_id = s.conference_id
WHERE s.status <> 'draft';

INSERT INTO presentations(id, application_id, title, abstract, content, materials_url)
SELECT s.talk_id, s.application_id, s.title,
       'Обзор метода, данные эксперимента и оценка результатов.', 'Демонстрационные материалы.',
       'https://materials.example.test/' || s.person_number
FROM seed_speakers s;
INSERT INTO presentation_speakers (presentation_id, person_id)
SELECT talk_id, person_id FROM seed_speakers;
WITH schedule AS (
    SELECT s.talk_id, c.venue_number, s.namespace, s.starts_on,
           row_number() OVER (PARTITION BY s.conference_id ORDER BY s.person_number) - 1 AS slot
    FROM seed_speakers s JOIN seed_conferences c ON c.id = s.conference_id
    WHERE s.status = 'accepted' AND c.status = 'published'
), selected AS (
    SELECT *, starts_on::timestamp + interval '09:00' + make_interval(days => (slot / 96)::int)
           + make_interval(mins => (slot % 96 / 4 * 25)::int) AS starts
    FROM schedule WHERE slot < 288
)
UPDATE presentations p SET room_id = md5(s.namespace || ':room:' || s.venue_number || ':' || (1 + s.slot % 4))::uuid,
    starts_at = s.starts, ends_at = s.starts + interval '25 minutes'
FROM selected s WHERE p.id = s.talk_id;
