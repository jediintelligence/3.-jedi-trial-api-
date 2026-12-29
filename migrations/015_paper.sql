-- Only frozen paper decisions. Existing quote_history holds the full timing series.
CREATE TABLE IF NOT EXISTS __SCHEMA__.paper_pick (
    ticket_id TEXT PRIMARY KEY, market_id TEXT NOT NULL, sport TEXT, selection TEXT NOT NULL,
    source TEXT, price DOUBLE PRECISION, locked_utc TEXT NOT NULL, start_utc TEXT);
CREATE TABLE IF NOT EXISTS __SCHEMA__.paper_outcome (
    ticket_id TEXT NOT NULL, source TEXT NOT NULL, observed_utc TEXT NOT NULL, outcome TEXT NOT NULL,
    PRIMARY KEY (ticket_id, source, observed_utc, outcome));
ALTER TABLE __SCHEMA__.paper_pick ENABLE ROW LEVEL SECURITY;
ALTER TABLE __SCHEMA__.paper_outcome ENABLE ROW LEVEL SECURITY;
INSERT INTO __SCHEMA__.schema_migrations VALUES (15, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
REVOKE ALL ON ALL TABLES IN SCHEMA __SCHEMA__ FROM PUBLIC;
