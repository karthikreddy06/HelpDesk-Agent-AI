-- Least-privilege roles for the HR/IT demo.
-- helpdesk_ro : read-only on the six tables.
-- helpdesk_app: read on all six + INSERT/UPDATE on tickets (used by MCP server).
-- Passwords are deliberately NOT stored here. init_database sets them from
-- environment-supplied values using safely quoted administrator DDL.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'helpdesk_ro') THEN
        CREATE ROLE helpdesk_ro LOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'helpdesk_app') THEN
        CREATE ROLE helpdesk_app LOGIN;
    END IF;
END
$$;

DO $$
DECLARE
    db TEXT := current_database();
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO helpdesk_ro, helpdesk_app', db);
END
$$;

GRANT USAGE ON SCHEMA public TO helpdesk_ro, helpdesk_app;

GRANT SELECT ON departments, employees, leave_balances, leave_requests,
              it_assets, tickets
    TO helpdesk_ro, helpdesk_app;

GRANT INSERT, UPDATE ON tickets TO helpdesk_app;
GRANT SELECT ON employee_credentials TO helpdesk_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON auth_sessions, conversations, conversation_messages TO helpdesk_app;
GRANT USAGE, SELECT ON SEQUENCE conversation_messages_message_id_seq TO helpdesk_app;
