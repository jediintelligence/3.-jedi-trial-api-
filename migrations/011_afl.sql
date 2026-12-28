-- AFL fixtures and scores from Squiggle, and when each season was last asked for.
CREATE TABLE IF NOT EXISTS __SCHEMA__.afl_game (
    game_id BIGINT PRIMARY KEY, year INTEGER NOT NULL, round INTEGER, start_epoch BIGINT NOT NULL,
    home TEXT NOT NULL, away TEXT NOT NULL, home_score INTEGER, away_score INTEGER, complete INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS __SCHEMA__.afl_fetch (year INTEGER PRIMARY KEY, at_epoch DOUBLE PRECISION NOT NULL);
INSERT INTO __SCHEMA__.schema_migrations VALUES (11, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
REVOKE ALL ON ALL TABLES IN SCHEMA __SCHEMA__ FROM PUBLIC;
