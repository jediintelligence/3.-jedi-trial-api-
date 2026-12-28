-- The model each provider says actually answered, so a silent swap can be seen.
CREATE TABLE IF NOT EXISTS __SCHEMA__.ai_served (call_id TEXT PRIMARY KEY, served TEXT NOT NULL);
INSERT INTO __SCHEMA__.schema_migrations VALUES (12, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
REVOKE ALL ON ALL TABLES IN SCHEMA __SCHEMA__ FROM PUBLIC;
