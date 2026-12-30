-- Bootstrap roles and databases. Run once with psql as "postgres" on ontology_db.
-- LOCAL AND CI ONLY: the passwords below are throwaway values, never reuse them elsewhere.

-- Neither role is a superuser, so table privileges are really enforced at runtime
CREATE ROLE etl_admin LOGIN PASSWORD 'etl_pass' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE app_user LOGIN PASSWORD 'app_pass' NOSUPERUSER NOCREATEDB NOCREATEROLE;

-- etl_admin owns the databases and schemas, so Alembic can create and drop tables.
-- app_user receives explicit grants inside each migration, not here.
ALTER DATABASE ontology_db OWNER TO etl_admin;
ALTER SCHEMA public OWNER TO etl_admin;

-- Separate database for automated tests, which truncate all tables
CREATE DATABASE ontology_test OWNER etl_admin;

-- Schema ownership is per database, so reconnect before changing it
\connect ontology_test
ALTER SCHEMA public OWNER TO etl_admin;
