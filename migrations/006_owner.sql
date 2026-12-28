-- Migration 006: which member is the owner's phone. Set by hand. Forward-only.
CREATE SCHEMA IF NOT EXISTS __SCHEMA__;
REVOKE ALL ON SCHEMA __SCHEMA__ FROM PUBLIC;

ALTER TABLE __SCHEMA__.members ADD COLUMN IF NOT EXISTS owner INTEGER NOT NULL DEFAULT 0;
INSERT INTO __SCHEMA__.schema_migrations VALUES (6, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
