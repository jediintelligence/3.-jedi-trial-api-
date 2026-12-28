-- Migration 005: invite codes (hashed) and the marked single-operator confirm.
-- Forward-only; nothing here drops anything. trial_result keeps its two-person check.
CREATE SCHEMA IF NOT EXISTS __SCHEMA__;
REVOKE ALL ON SCHEMA __SCHEMA__ FROM PUBLIC;

CREATE TABLE IF NOT EXISTS __SCHEMA__.invite_code (
    code_hash TEXT PRIMARY KEY, member_id TEXT, created_at_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.self_confirm (
    result_id TEXT PRIMARY KEY REFERENCES __SCHEMA__.trial_result(result_id),
    member_id TEXT NOT NULL, confirmed_at_utc TEXT NOT NULL, confirm_hash TEXT NOT NULL);
INSERT INTO __SCHEMA__.schema_migrations VALUES (5, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
