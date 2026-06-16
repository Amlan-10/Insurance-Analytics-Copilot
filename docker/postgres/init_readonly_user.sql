-- ============================================================
--  Create read-only user for the application.
--  This runs AFTER the main schema is loaded (02_readonly_user.sql).
-- ============================================================

-- Create the read-only role
CREATE ROLE insurance_readonly WITH
    LOGIN
    PASSWORD 'readonlypass123'
    CONNECTION LIMIT 50;

-- Grant connect on database
GRANT CONNECT ON DATABASE insurance_db TO insurance_readonly;

-- Grant usage on schema
GRANT USAGE ON SCHEMA public TO insurance_readonly;

-- Grant SELECT on all existing tables and views
GRANT SELECT ON ALL TABLES IN SCHEMA public TO insurance_readonly;

-- Grant SELECT on future tables (important for schema migrations)
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT ON TABLES TO insurance_readonly;

-- Explicitly DENY all write operations (belt-and-suspenders)
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA public FROM insurance_readonly;
REVOKE CREATE ON SCHEMA public FROM insurance_readonly;

-- Set a statement timeout for the readonly user (30 seconds)
ALTER ROLE insurance_readonly SET statement_timeout = '30s';

-- Confirm
DO $$
BEGIN
    RAISE NOTICE 'Read-only user insurance_readonly created successfully.';
END $$;
