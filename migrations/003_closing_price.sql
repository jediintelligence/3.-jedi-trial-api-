-- Migration 003: the last quote before the jump, for CLV. Outside the lock hash.
-- Forward-only; nothing here drops anything.
CREATE SCHEMA IF NOT EXISTS __SCHEMA__;
REVOKE ALL ON SCHEMA __SCHEMA__ FROM PUBLIC;

ALTER TABLE __SCHEMA__.trial_ticket ADD COLUMN IF NOT EXISTS closing_price DOUBLE PRECISION;
INSERT INTO __SCHEMA__.schema_migrations VALUES (3, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
