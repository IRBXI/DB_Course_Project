SELECT set_config('search_path', format('%I, pg_catalog, pg_temp', current_schema()), true);

CREATE FUNCTION create_attendee(p_email text, p_name text, p_hash text)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE
    account_id uuid;
BEGIN
    INSERT INTO persons (email, display_name, password_hash)
    VALUES (p_email, p_name, p_hash)
    RETURNING id INTO account_id;

    INSERT INTO person_roles (person_id, role) VALUES (account_id, 'attendee');
    RETURN account_id;
END;
$$;

REVOKE ALL ON FUNCTION create_attendee(text, text, text) FROM PUBLIC;
