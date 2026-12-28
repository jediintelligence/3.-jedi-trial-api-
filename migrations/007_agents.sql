-- AI engine: provider limits, calls, coach notes, sheet versions and shadow runs.
CREATE TABLE IF NOT EXISTS __SCHEMA__.provider_limit (
    provider TEXT PRIMARY KEY, model TEXT NOT NULL, rpm INTEGER NOT NULL, rpd INTEGER NOT NULL,
    measured_at_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.agent_call (
    call_id TEXT PRIMARY KEY, at_epoch DOUBLE PRECISION NOT NULL, day_awst TEXT NOT NULL,
    day_provider TEXT NOT NULL, agent TEXT NOT NULL, role TEXT NOT NULL, provider TEXT NOT NULL,
    model TEXT NOT NULL, market_id TEXT, status TEXT NOT NULL, tokens INTEGER, latency_ms INTEGER, breaker_s INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS __SCHEMA__.agent_read (
    agent TEXT NOT NULL, market_id TEXT NOT NULL, version INTEGER NOT NULL, source TEXT NOT NULL,
    body TEXT NOT NULL, read_at_utc TEXT NOT NULL, PRIMARY KEY (agent, market_id));
CREATE TABLE IF NOT EXISTS __SCHEMA__.coach_note (
    price REAL, stake REAL, cost REAL NOT NULL DEFAULT 0,
    ticket_id TEXT PRIMARY KEY, sport TEXT NOT NULL, gate TEXT NOT NULL, note TEXT NOT NULL,
    structural INTEGER NOT NULL DEFAULT 0, created_at_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.agent_version (
    agent TEXT NOT NULL, version INTEGER NOT NULL, sheet TEXT NOT NULL, decision TEXT, reason TEXT NOT NULL,
    made_at_utc TEXT NOT NULL, current INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (agent, version));
CREATE TABLE IF NOT EXISTS __SCHEMA__.agent_proposal (
    proposal_id TEXT PRIMARY KEY, agent TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL,
    reason TEXT NOT NULL, status TEXT NOT NULL, made_at_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.shadow_read (
    proposal_id TEXT NOT NULL, market_id TEXT NOT NULL, incumbent TEXT NOT NULL,
    challenger TEXT NOT NULL, read_at_utc TEXT NOT NULL, PRIMARY KEY (proposal_id, market_id));
CREATE TABLE IF NOT EXISTS __SCHEMA__.plugin_log (
    log_id TEXT PRIMARY KEY, plugin TEXT NOT NULL, response_hash TEXT NOT NULL, at_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.agent_message (
    message_id TEXT PRIMARY KEY, agent TEXT NOT NULL, ticket_id TEXT NOT NULL, question TEXT NOT NULL,
    answer TEXT NOT NULL, source TEXT NOT NULL, at_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.signal (
    signal_id TEXT PRIMARY KEY, cycle TEXT NOT NULL, market_id TEXT NOT NULL, feature TEXT NOT NULL,
    runner TEXT NOT NULL, value DOUBLE PRECISION NOT NULL, agent TEXT NOT NULL, version INTEGER NOT NULL,
    provider TEXT NOT NULL, call_id TEXT NOT NULL, at_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.agent_veto (
    market_id TEXT NOT NULL, runner TEXT NOT NULL, agent TEXT NOT NULL, version INTEGER NOT NULL,
    provider TEXT NOT NULL, call_id TEXT NOT NULL, reason TEXT NOT NULL, at_utc TEXT NOT NULL,
    PRIMARY KEY (market_id, runner, agent));
CREATE TABLE IF NOT EXISTS __SCHEMA__.field_snapshot (
    market_id TEXT NOT NULL, at_utc TEXT NOT NULL, runner_count INTEGER NOT NULL, runners TEXT NOT NULL,
    PRIMARY KEY (market_id, at_utc));
CREATE TABLE IF NOT EXISTS __SCHEMA__.scratching (
    market_id TEXT NOT NULL, runner TEXT NOT NULL, detected_at_utc TEXT NOT NULL, previous_at_utc TEXT NOT NULL,
    count_before INTEGER NOT NULL, count_after INTEGER NOT NULL, source TEXT NOT NULL,
    PRIMARY KEY (market_id, runner));
CREATE TABLE IF NOT EXISTS __SCHEMA__.card_note (
    note_id TEXT PRIMARY KEY, market_id TEXT NOT NULL, note TEXT NOT NULL, member_id TEXT NOT NULL,
    at_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.fetch_log (
    at_epoch DOUBLE PRECISION PRIMARY KEY, day_awst TEXT NOT NULL, kind TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.market_state (market_id TEXT PRIMARY KEY, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.competition (
    sport TEXT NOT NULL, name TEXT NOT NULL, allowed INTEGER NOT NULL DEFAULT 0, seen_at_utc TEXT NOT NULL,
    PRIMARY KEY (sport, name));
CREATE TABLE IF NOT EXISTS __SCHEMA__.clv_sample (ticket_id TEXT PRIMARY KEY, at_utc TEXT NOT NULL);
ALTER TABLE __SCHEMA__.trial_ticket ADD COLUMN IF NOT EXISTS agents TEXT;
ALTER TABLE __SCHEMA__.trial_ticket ADD COLUMN IF NOT EXISTS veto_reason TEXT;
UPDATE __SCHEMA__.quote_governor SET daily_budget = 12;
REVOKE ALL ON ALL TABLES IN SCHEMA __SCHEMA__ FROM PUBLIC;
INSERT INTO __SCHEMA__.schema_migrations VALUES (7, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
