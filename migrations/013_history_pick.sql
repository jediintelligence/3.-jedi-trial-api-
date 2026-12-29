-- The History pick for a race, saved once before it starts.
CREATE TABLE IF NOT EXISTS __SCHEMA__.history_pick (
    market_id TEXT PRIMARY KEY, runner TEXT NOT NULL, chance DOUBLE PRECISION NOT NULL, made_at_utc TEXT NOT NULL);
ALTER TABLE __SCHEMA__.history_pick ENABLE ROW LEVEL SECURITY;
INSERT INTO __SCHEMA__.schema_migrations VALUES (13, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
REVOKE ALL ON ALL TABLES IN SCHEMA __SCHEMA__ FROM PUBLIC;
