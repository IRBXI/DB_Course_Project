CREATE INDEX sessions_expiry_idx ON sessions (expires_at);

CREATE INDEX cities_name_idx ON cities (lower(name));

CREATE INDEX conference_request_history_request_idx ON conference_request_history (request_id, id);

CREATE INDEX conferences_status_date_idx ON conferences (status, starts_at, id);

CREATE INDEX role_assignments_conference_idx ON role_assignments (conference_id, ROLE, person_id);

CREATE INDEX speaker_requirements_conference_idx ON speaker_requirements (conference_id);

CREATE INDEX registrations_person_idx ON registrations (person_id, id);

CREATE INDEX registration_history_confirmed_idx ON registration_history (registration_id, recorded_at)
    WHERE status = 'confirmed';

CREATE INDEX speaker_application_history_decisions_idx
    ON speaker_application_history (application_id, recorded_at, id)
    WHERE status IN ('accepted', 'rejected', 'revision');

CREATE INDEX registrations_option_idx ON registrations (option_id);

CREATE INDEX presentations_room_idx ON presentations (room_id);

CREATE INDEX application_requirements_requirement_idx ON speaker_application_requirements (requirement_id);
