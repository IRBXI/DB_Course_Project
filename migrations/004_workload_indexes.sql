CREATE INDEX IF NOT EXISTS idx_moderation_queue_period
    ON speaker_applications(created_at, id) WHERE status IN ('submitted', 'revision');
CREATE INDEX IF NOT EXISTS idx_registration_awaiting_period
    ON registrations(option_id, registered_at, id) WHERE status = 'awaiting_payment';
CREATE INDEX IF NOT EXISTS idx_payment_event_latest
    ON payment_events(registration_id, received_at DESC, event_id DESC);
CREATE INDEX IF NOT EXISTS idx_presentation_program_order
    ON presentations(starts_at, id) WHERE room_id IS NOT NULL;
