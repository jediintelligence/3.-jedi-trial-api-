-- Tracks as the feed returns them, and the state each is in. AFL and NRL futures switched on, once.
CREATE TABLE IF NOT EXISTS __SCHEMA__.track (
    name TEXT PRIMARY KEY, zone TEXT, state TEXT, seen_at_utc TEXT NOT NULL);
UPDATE __SCHEMA__.competition SET allowed = 1 WHERE sport IN ('AFL','NRL') AND name = sport
    AND NOT EXISTS (SELECT 1 FROM __SCHEMA__.schema_migrations WHERE version = 8);
INSERT INTO __SCHEMA__.schema_migrations VALUES (8, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
REVOKE ALL ON ALL TABLES IN SCHEMA __SCHEMA__ FROM PUBLIC;
