-- The lay price and matched amount stored with every price.
ALTER TABLE __SCHEMA__.quote_history ADD COLUMN IF NOT EXISTS lay DOUBLE PRECISION;
ALTER TABLE __SCHEMA__.quote_history ADD COLUMN IF NOT EXISTS matched DOUBLE PRECISION;
INSERT INTO __SCHEMA__.schema_migrations VALUES (9, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
REVOKE ALL ON ALL TABLES IN SCHEMA __SCHEMA__ FROM PUBLIC;
