-- Keep the original routing code on market, expose the actual league to readers.
CREATE TABLE IF NOT EXISTS __SCHEMA__.market_league (
    market_id TEXT PRIMARY KEY REFERENCES __SCHEMA__.market(market_id) ON DELETE CASCADE,
    league TEXT NOT NULL);
ALTER TABLE __SCHEMA__.market_league ENABLE ROW LEVEL SECURITY;
CREATE OR REPLACE VIEW __SCHEMA__.display_market AS
    SELECT m.market_id, COALESCE(l.league,m.sport) AS sport, m.market_type, m.event_start_utc,
           m.venue, m.race_no, m.market_name
    FROM __SCHEMA__.market m LEFT JOIN __SCHEMA__.market_league l ON l.market_id=m.market_id;
INSERT INTO __SCHEMA__.schema_migrations VALUES (16, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
REVOKE ALL ON ALL TABLES IN SCHEMA __SCHEMA__ FROM PUBLIC;
