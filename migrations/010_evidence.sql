-- Who won each priced race, what was known at each lock, and why picks were stopped.
CREATE TABLE IF NOT EXISTS __SCHEMA__.race_result (
    market_id TEXT NOT NULL, runner TEXT NOT NULL, status TEXT NOT NULL, recorded_at_utc TEXT NOT NULL,
    PRIMARY KEY (market_id, runner));
CREATE TABLE IF NOT EXISTS __SCHEMA__.runner_id (
    market_id TEXT NOT NULL, selection_id BIGINT NOT NULL, runner TEXT NOT NULL,
    PRIMARY KEY (market_id, selection_id));
CREATE TABLE IF NOT EXISTS __SCHEMA__.lock_evidence (
    ticket_id TEXT PRIMARY KEY, taken_at_utc TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.gate_log (
    market_id TEXT NOT NULL, at_utc TEXT NOT NULL, runner TEXT, failed TEXT, flags TEXT, conditions TEXT,
    PRIMARY KEY (market_id, at_utc));
INSERT INTO __SCHEMA__.schema_migrations VALUES (10, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
REVOKE ALL ON ALL TABLES IN SCHEMA __SCHEMA__ FROM PUBLIC;
