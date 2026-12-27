-- Migration 002: one price per runner per fetch cycle, for the price lines.
-- Forward-only; nothing here drops anything.
CREATE SCHEMA IF NOT EXISTS __SCHEMA__;
REVOKE ALL ON SCHEMA __SCHEMA__ FROM PUBLIC;

CREATE TABLE IF NOT EXISTS quote_history (
    market_id TEXT NOT NULL, runner TEXT NOT NULL,
    price DOUBLE PRECISION NOT NULL, fetched_at_utc TEXT NOT NULL,
    PRIMARY KEY (market_id, runner, fetched_at_utc));
INSERT INTO schema_migrations VALUES (2, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
