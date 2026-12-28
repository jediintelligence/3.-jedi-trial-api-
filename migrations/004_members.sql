-- Migration 004: trial members. Only a hash of each token is stored.
-- Forward-only; nothing here drops anything.
CREATE SCHEMA IF NOT EXISTS __SCHEMA__;
REVOKE ALL ON SCHEMA __SCHEMA__ FROM PUBLIC;

CREATE TABLE IF NOT EXISTS __SCHEMA__.members (
    member_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE,
    issued_at_utc TEXT NOT NULL, expires_at_utc TEXT NOT NULL,
    can_settle INTEGER NOT NULL DEFAULT 0);
INSERT INTO __SCHEMA__.schema_migrations VALUES (4, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
