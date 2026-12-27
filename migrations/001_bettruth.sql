-- Migration 001: engine.py's schema and db.py's additions, for Postgres.
-- Forward-only: later changes go in new files; nothing here drops anything.
-- Lives in its own schema (__SCHEMA__), which Supabase's public API does not expose.
CREATE SCHEMA IF NOT EXISTS __SCHEMA__;
REVOKE ALL ON SCHEMA __SCHEMA__ FROM PUBLIC;

CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trial (
    trial_id INTEGER PRIMARY KEY CHECK (trial_id = 1),
    state TEXT NOT NULL CHECK (state IN ('PENDING','OPEN','TRIAL_CLOSED')),
    unconfirmed_count INTEGER NOT NULL DEFAULT 0);
INSERT INTO trial VALUES (1, 'PENDING', 0) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS market (
    market_id TEXT PRIMARY KEY, sport TEXT NOT NULL,
    market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
    event_start_utc TEXT, scheduled_conclusion_utc TEXT, outcome_alert_raised_at TEXT,
    official_outcome_at_utc TEXT, venue TEXT, race_no TEXT, market_name TEXT,
    distance_m INTEGER, race_class TEXT,
    CHECK (market_type != 'FUTURES' OR scheduled_conclusion_utc IS NOT NULL));
CREATE TABLE IF NOT EXISTS settlement_authority (
    sport TEXT NOT NULL,
    market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
    authority_name TEXT NOT NULL, official_domain TEXT NOT NULL, url_pattern TEXT NOT NULL,
    validated_by TEXT, validated_at_utc TEXT, PRIMARY KEY (sport, market_type));
INSERT INTO settlement_authority VALUES
 ('TB','MATCH','RWWA','racingwa.com.au','^https?://([a-z0-9-]+\.)*racingwa\.com\.au(/|$)','owner','2026-12-26T00:00:00Z'),
 ('HRN','MATCH','RWWA','racingwa.com.au','^https?://([a-z0-9-]+\.)*racingwa\.com\.au(/|$)','owner','2026-12-26T00:00:00Z'),
 ('GRY','MATCH','RWWA','racingwa.com.au','^https?://([a-z0-9-]+\.)*racingwa\.com\.au(/|$)','owner','2026-12-26T00:00:00Z'),
 ('AFL','FUTURES','AFL Official','afl.com.au','^https?://([a-z0-9-]+\.)*afl\.com\.au(/|$)','owner','2026-12-26T00:00:00Z'),
 ('NRL','FUTURES','NRL Official','nrl.com','^https?://([a-z0-9-]+\.)*nrl\.com(/|$)','owner','2026-12-26T00:00:00Z')
 ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS operator_registry (
    operator_id TEXT PRIMARY KEY, deep_link_template TEXT, terms_url TEXT,
    health TEXT NOT NULL CHECK (health IN ('OK','DEAD','UNVERIFIED')),
    verified_by TEXT, verified_at TEXT, health_checked_at TEXT, commission_rate TEXT NOT NULL,
    supports_multis INTEGER NOT NULL CHECK (supports_multis IN (0,1)),
    preferred_singles INTEGER NOT NULL CHECK (preferred_singles IN (0,1)));
CREATE TABLE IF NOT EXISTS operator_market_type (
    operator_id TEXT NOT NULL REFERENCES operator_registry(operator_id),
    market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
    PRIMARY KEY (operator_id, market_type));
CREATE TABLE IF NOT EXISTS trial_ticket (
    ticket_id TEXT PRIMARY KEY, market_id TEXT NOT NULL REFERENCES market(market_id),
    market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
    selection TEXT NOT NULL, stake DOUBLE PRECISION NOT NULL CHECK (stake > 0),
    operator_id TEXT NOT NULL REFERENCES operator_registry(operator_id),
    chain_seq INTEGER, prev_hash TEXT, lock_hash TEXT,
    price_taken DOUBLE PRECISION CHECK (price_taken IS NULL OR price_taken > 1.0),
    lock_time_utc TEXT, event_start_utc TEXT,
    in_carry_list INTEGER NOT NULL DEFAULT 0 CHECK (in_carry_list IN (0,1)),
    selection_source TEXT CHECK (selection_source IN ('MODEL','FAVOURITE','FUSION')),
    confidence DOUBLE PRECISION, floor_price DOUBLE PRECISION, stub INTEGER,
    gates_failed TEXT, gates_pick TEXT, gates_flags TEXT,
    CHECK (in_carry_list = 0 OR market_type = 'FUTURES'));
CREATE UNIQUE INDEX IF NOT EXISTS idx_trial_ticket_chain_seq ON trial_ticket(chain_seq) WHERE chain_seq IS NOT NULL;
CREATE TABLE IF NOT EXISTS ticket_leg (
    ticket_leg_id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES trial_ticket(ticket_id),
    market_id TEXT NOT NULL REFERENCES market(market_id),
    market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
    selection TEXT NOT NULL, odds DOUBLE PRECISION NOT NULL CHECK (odds > 1.0));
CREATE TABLE IF NOT EXISTS trial_result (
    result_id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES trial_ticket(ticket_id),
    market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
    outcome TEXT NOT NULL CHECK (outcome IN ('WIN','LOSS','VOID','UNSETTLED')),
    void_reason TEXT, official_source_url TEXT NOT NULL, entered_by TEXT NOT NULL,
    entered_at_utc TEXT NOT NULL,
    confirm_status TEXT NOT NULL CHECK (confirm_status IN ('UNCONFIRMED','CONFIRMED')),
    confirmed_by TEXT CHECK (confirmed_by IS NULL OR confirmed_by != entered_by),
    confirmed_at_utc TEXT, settlement_hash TEXT NOT NULL, confirm_hash TEXT,
    supersedes TEXT REFERENCES trial_result(result_id) DEFERRABLE INITIALLY DEFERRED,
    superseded_by TEXT REFERENCES trial_result(result_id) DEFERRABLE INITIALLY DEFERRED,
    CHECK (outcome != 'VOID' OR (void_reason IS NOT NULL AND void_reason IN ('ABANDONED','POSTPONED','NOT_HELD'))),
    CHECK (void_reason IS NULL OR void_reason != 'NOT_HELD' OR market_type = 'FUTURES'),
    CHECK (confirm_status != 'CONFIRMED' OR confirm_hash IS NOT NULL));
CREATE INDEX IF NOT EXISTS idx_trial_result_ticket_id ON trial_result(ticket_id);
CREATE TABLE IF NOT EXISTS trial_result_leg (
    leg_id TEXT PRIMARY KEY, result_id TEXT NOT NULL REFERENCES trial_result(result_id),
    ticket_leg_id TEXT NOT NULL REFERENCES ticket_leg(ticket_leg_id),
    market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
    outcome TEXT NOT NULL CHECK (outcome IN ('WIN','LOSS','VOID','UNSETTLED')),
    void_reason TEXT, official_source_url TEXT NOT NULL, settled_at_utc TEXT,
    CHECK (outcome != 'VOID' OR (void_reason IS NOT NULL AND void_reason IN ('ABANDONED','POSTPONED','NOT_HELD'))),
    CHECK (void_reason IS NULL OR void_reason != 'NOT_HELD' OR market_type = 'FUTURES'));
CREATE TABLE IF NOT EXISTS quote_governor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    credits_remaining INTEGER NOT NULL DEFAULT 500, daily_cycles_used INTEGER NOT NULL DEFAULT 0,
    daily_budget INTEGER NOT NULL DEFAULT 16, cycle_missed_count INTEGER NOT NULL DEFAULT 0,
    last_reset_date_utc TEXT NOT NULL DEFAULT '2026-12-26',
    last_reset_month_utc TEXT NOT NULL DEFAULT '2026-12',
    last_poll_epoch DOUBLE PRECISION NOT NULL DEFAULT 0, hard_stop INTEGER NOT NULL DEFAULT 0);
INSERT INTO quote_governor (id) VALUES (1) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS runner (
    market_id TEXT NOT NULL REFERENCES market, selection_id BIGINT NOT NULL, saddlecloth INTEGER,
    name TEXT NOT NULL, barrier INTEGER, weight DOUBLE PRECISION, weight_units TEXT, jockey TEXT,
    form TEXT, form_record TEXT, PRIMARY KEY (market_id, selection_id));
CREATE TABLE IF NOT EXISTS quote (
    ticket_id TEXT PRIMARY KEY, fused_price DOUBLE PRECISION NOT NULL, fetched_at_utc TEXT NOT NULL);

-- engine.py's triggers.
CREATE OR REPLACE FUNCTION trg_leg_requires_multi() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (SELECT o.supports_multis FROM __SCHEMA__.trial_ticket t
        JOIN __SCHEMA__.operator_registry o ON o.operator_id = t.operator_id
        WHERE t.ticket_id = NEW.ticket_id) IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'operator does not support multis' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE FUNCTION trg_market_type_fixed_with_ticket() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.market_type IS DISTINCT FROM NEW.market_type
       AND EXISTS (SELECT 1 FROM __SCHEMA__.trial_ticket WHERE market_id = OLD.market_id) THEN
        RAISE EXCEPTION 'market.market_type cannot change once a ticket exists'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE FUNCTION trg_ticket_type_matches() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.market_type IS DISTINCT FROM
       (SELECT market_type FROM __SCHEMA__.market WHERE market_id = NEW.market_id) THEN
        RAISE EXCEPTION 'trial_ticket.market_type must equal market.market_type'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE FUNCTION trg_market_type_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.market_type IS DISTINCT FROM NEW.market_type THEN
        RAISE EXCEPTION '%.market_type is immutable', TG_TABLE_NAME
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER trg_leg_requires_multi_operator BEFORE INSERT ON ticket_leg
    FOR EACH ROW EXECUTE FUNCTION trg_leg_requires_multi();
CREATE OR REPLACE TRIGGER trg_market_type_immutable_with_ticket BEFORE UPDATE OF market_type ON market
    FOR EACH ROW EXECUTE FUNCTION trg_market_type_fixed_with_ticket();
CREATE OR REPLACE TRIGGER trg_ticket_market_type_matches_market BEFORE INSERT ON trial_ticket
    FOR EACH ROW EXECUTE FUNCTION trg_ticket_type_matches();
CREATE OR REPLACE TRIGGER trg_ticket_market_type_immutable BEFORE UPDATE OF market_type ON trial_ticket
    FOR EACH ROW EXECUTE FUNCTION trg_market_type_immutable();
CREATE OR REPLACE TRIGGER trg_result_market_type_immutable BEFORE UPDATE OF market_type ON trial_result
    FOR EACH ROW EXECUTE FUNCTION trg_market_type_immutable();
CREATE OR REPLACE TRIGGER trg_leg_market_type_immutable BEFORE UPDATE OF market_type ON trial_result_leg
    FOR EACH ROW EXECUTE FUNCTION trg_market_type_immutable();
INSERT INTO schema_migrations VALUES (1, to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))
 ON CONFLICT DO NOTHING;
