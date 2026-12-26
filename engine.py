# Note: An UNSETTLED parent result is the live result; resolving it requires supersedes.

import hashlib
import os
import re
import sqlite3
import tempfile
import time
import urllib.error
from datetime import datetime, timezone

GENESIS_HASH = "0" * 64
DB_PATH = os.environ.get("JEDI_PHASE4_DB", "jedi_phase4_local.sqlite")

MIGRATION_001_STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY,
        applied_at_utc TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS trial (
        trial_id INTEGER PRIMARY KEY CHECK (trial_id = 1),
        state TEXT NOT NULL CHECK (state IN ('PENDING','OPEN','TRIAL_CLOSED')),
        unconfirmed_count INTEGER NOT NULL DEFAULT 0
    )""",
    "INSERT OR IGNORE INTO trial (trial_id, state, unconfirmed_count) VALUES (1, 'PENDING', 0)",
    """CREATE TABLE IF NOT EXISTS market (
        market_id TEXT PRIMARY KEY,
        sport TEXT NOT NULL,
        market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
        event_start_utc TEXT NULL,
        scheduled_conclusion_utc TEXT NULL,
        outcome_alert_raised_at TEXT NULL,
        official_outcome_at_utc TEXT NULL,
        CHECK (market_type != 'FUTURES' OR scheduled_conclusion_utc IS NOT NULL)
    )""",
    """CREATE TABLE IF NOT EXISTS settlement_authority (
        sport TEXT NOT NULL,
        market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
        authority_name TEXT NOT NULL,
        official_domain TEXT NOT NULL,
        url_pattern TEXT NOT NULL,
        validated_by TEXT NULL,
        validated_at_utc TEXT NULL,
        PRIMARY KEY (sport, market_type)
    )""",
    """INSERT OR IGNORE INTO settlement_authority VALUES
     ('TB','MATCH','RWWA','racingwa.com.au','^https?://([a-z0-9-]+\\.)*racingwa\\.com\\.au(/|$)','owner','2026-12-26T00:00:00Z'),
     ('HRN','MATCH','RWWA','racingwa.com.au','^https?://([a-z0-9-]+\\.)*racingwa\\.com\\.au(/|$)','owner','2026-12-26T00:00:00Z'),
     ('GRY','MATCH','RWWA','racingwa.com.au','^https?://([a-z0-9-]+\\.)*racingwa\\.com\\.au(/|$)','owner','2026-12-26T00:00:00Z'),
     ('AFL','FUTURES','AFL Official','afl.com.au','^https?://([a-z0-9-]+\\.)*afl\\.com\\.au(/|$)','owner','2026-12-26T00:00:00Z'),
     ('NRL','FUTURES','NRL Official','nrl.com','^https?://([a-z0-9-]+\\.)*nrl\\.com(/|$)','owner','2026-12-26T00:00:00Z')""",
    """CREATE TABLE IF NOT EXISTS trial_ticket (
        ticket_id TEXT PRIMARY KEY,
        market_id TEXT NOT NULL REFERENCES market(market_id),
        market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
        selection TEXT NOT NULL,
        stake REAL NOT NULL CHECK (stake > 0),
        operator_id TEXT NOT NULL REFERENCES operator_registry(operator_id),
        chain_seq INTEGER NULL,
        prev_hash TEXT NULL,
        lock_hash TEXT NULL,
        price_taken REAL NULL CHECK (price_taken IS NULL OR price_taken > 1.0),
        lock_time_utc TEXT NULL,
        event_start_utc TEXT NULL,
        in_carry_list INTEGER NOT NULL DEFAULT 0 CHECK (in_carry_list IN (0,1)),
        CHECK (in_carry_list = 0 OR market_type = 'FUTURES')
    )""",
    """CREATE UNIQUE INDEX IF NOT EXISTS idx_trial_ticket_chain_seq
        ON trial_ticket(chain_seq) WHERE chain_seq IS NOT NULL""",
    """CREATE TABLE IF NOT EXISTS ticket_leg (
        ticket_leg_id TEXT PRIMARY KEY,
        ticket_id TEXT NOT NULL REFERENCES trial_ticket(ticket_id),
        market_id TEXT NOT NULL REFERENCES market(market_id),
        market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
        selection TEXT NOT NULL,
        odds REAL NOT NULL CHECK (odds > 1.0)
    )""",
    """CREATE TABLE IF NOT EXISTS trial_result (
        result_id TEXT PRIMARY KEY,
        ticket_id TEXT NOT NULL REFERENCES trial_ticket(ticket_id),
        market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
        outcome TEXT NOT NULL CHECK (outcome IN ('WIN','LOSS','VOID','UNSETTLED')),
        void_reason TEXT NULL,
        official_source_url TEXT NOT NULL,
        entered_by TEXT NOT NULL,
        entered_at_utc TEXT NOT NULL,
        confirm_status TEXT NOT NULL CHECK (confirm_status IN ('UNCONFIRMED','CONFIRMED')),
        confirmed_by TEXT NULL CHECK (confirmed_by IS NULL OR confirmed_by != entered_by),
        confirmed_at_utc TEXT NULL,
        settlement_hash TEXT NOT NULL,
        confirm_hash TEXT NULL,
        supersedes TEXT NULL REFERENCES trial_result(result_id),
        superseded_by TEXT NULL REFERENCES trial_result(result_id),
        CHECK (outcome != 'VOID' OR (void_reason IS NOT NULL AND void_reason IN ('ABANDONED','POSTPONED','NOT_HELD'))),
        CHECK (void_reason IS NULL OR void_reason != 'NOT_HELD' OR market_type = 'FUTURES'),
        CHECK (confirm_status != 'CONFIRMED' OR confirm_hash IS NOT NULL)
    )""",
    """CREATE TABLE IF NOT EXISTS trial_result_leg (
        leg_id TEXT PRIMARY KEY,
        result_id TEXT NOT NULL REFERENCES trial_result(result_id),
        ticket_leg_id TEXT NOT NULL REFERENCES ticket_leg(ticket_leg_id),
        market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
        outcome TEXT NOT NULL CHECK (outcome IN ('WIN','LOSS','VOID','UNSETTLED')),
        void_reason TEXT NULL,
        official_source_url TEXT NOT NULL,
        settled_at_utc TEXT NULL,
        CHECK (outcome != 'VOID' OR (void_reason IS NOT NULL AND void_reason IN ('ABANDONED','POSTPONED','NOT_HELD'))),
        CHECK (void_reason IS NULL OR void_reason != 'NOT_HELD' OR market_type = 'FUTURES')
    )""",
    """CREATE TABLE IF NOT EXISTS operator_registry (
        operator_id TEXT PRIMARY KEY,
        deep_link_template TEXT NULL,
        terms_url TEXT NULL,
        health TEXT NOT NULL CHECK (health IN ('OK','DEAD','UNVERIFIED')),
        verified_by TEXT NULL,
        verified_at TEXT NULL,
        health_checked_at TEXT NULL,
        commission_rate TEXT NOT NULL,
        supports_multis INTEGER NOT NULL CHECK (supports_multis IN (0,1)),
        preferred_singles INTEGER NOT NULL CHECK (preferred_singles IN (0,1))
    )""",
    """CREATE TABLE IF NOT EXISTS operator_market_type (
        operator_id TEXT NOT NULL REFERENCES operator_registry(operator_id),
        market_type TEXT NOT NULL CHECK (market_type IN ('MATCH','FUTURES','LINE','SPECIAL')),
        PRIMARY KEY (operator_id, market_type)
    )""",
    """CREATE TABLE IF NOT EXISTS quote_governor (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        credits_remaining INTEGER NOT NULL DEFAULT 500,
        daily_cycles_used INTEGER NOT NULL DEFAULT 0,
        daily_budget INTEGER NOT NULL DEFAULT 16,
        cycle_missed_count INTEGER NOT NULL DEFAULT 0,
        last_reset_date_utc TEXT NOT NULL DEFAULT '2026-12-26',
        last_reset_month_utc TEXT NOT NULL DEFAULT '2026-12',
        last_poll_epoch REAL NOT NULL DEFAULT 0,
        hard_stop INTEGER NOT NULL DEFAULT 0
    )""",
    "INSERT OR IGNORE INTO quote_governor (id) VALUES (1)",
    """CREATE TRIGGER IF NOT EXISTS trg_leg_requires_multi_operator
    BEFORE INSERT ON ticket_leg
    WHEN (SELECT o.supports_multis FROM trial_ticket t
          JOIN operator_registry o ON o.operator_id = t.operator_id
          WHERE t.ticket_id = NEW.ticket_id) IS NOT 1
    BEGIN
        SELECT RAISE(ABORT, 'operator does not support multis');
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_market_type_immutable_with_ticket
    BEFORE UPDATE OF market_type ON market
    WHEN OLD.market_type IS NOT NEW.market_type
     AND EXISTS (SELECT 1 FROM trial_ticket WHERE market_id = OLD.market_id)
    BEGIN
        SELECT RAISE(ABORT, 'market.market_type cannot change once a ticket exists');
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_ticket_market_type_matches_market
    BEFORE INSERT ON trial_ticket
    WHEN NEW.market_type IS NOT (SELECT market_type FROM market WHERE market_id = NEW.market_id)
    BEGIN
        SELECT RAISE(ABORT, 'trial_ticket.market_type must equal market.market_type');
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_ticket_market_type_immutable
    BEFORE UPDATE OF market_type ON trial_ticket
    WHEN OLD.market_type IS NOT NEW.market_type
    BEGIN
        SELECT RAISE(ABORT, 'trial_ticket.market_type is immutable');
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_result_market_type_immutable
    BEFORE UPDATE OF market_type ON trial_result
    WHEN OLD.market_type IS NOT NEW.market_type
    BEGIN
        SELECT RAISE(ABORT, 'trial_result.market_type is immutable');
    END""",
    """CREATE TRIGGER IF NOT EXISTS trg_leg_market_type_immutable
    BEFORE UPDATE OF market_type ON trial_result_leg
    WHEN OLD.market_type IS NOT NEW.market_type
    BEGIN
        SELECT RAISE(ABORT, 'trial_result_leg.market_type is immutable');
    END""",
]


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def month_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def apply_migrations(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = FULL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    prev_isolation = conn.isolation_level
    conn.isolation_level = None
    cur = conn.cursor()
    cur.execute("BEGIN IMMEDIATE")
    try:
        for stmt in MIGRATION_001_STATEMENTS:
            cur.execute(stmt)
        cur.execute(
            "INSERT OR IGNORE INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
            (1, now_utc()),
        )
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        raise
    finally:
        conn.isolation_level = prev_isolation


def _validate_authority_url(
    cur: sqlite3.Cursor, sport: str, market_type: str, official_source_url: str
) -> None:
    auth = cur.execute(
        "SELECT url_pattern FROM settlement_authority WHERE sport = ? AND market_type = ?",
        (sport, market_type),
    ).fetchone()
    if not auth:
        raise ValueError(f"No validated settlement_authority for ({sport}, {market_type})")
    if not re.match(auth[0], official_source_url):
        raise ValueError(
            f"official_source_url '{official_source_url}' does not match authority pattern '{auth[0]}'"
        )


def lock_ticket(conn: sqlite3.Connection, ticket_id: str, price_taken: float) -> dict:
    if price_taken <= 1.0:
        raise ValueError("price_taken must be > 1.0")
    prev_isolation = conn.isolation_level
    conn.isolation_level = None
    cur = conn.cursor()
    cur.execute("BEGIN EXCLUSIVE")
    try:
        row = cur.execute(
            "SELECT market_id, selection, stake, lock_time_utc, operator_id FROM trial_ticket WHERE ticket_id = ?",
            (ticket_id,),
        ).fetchone()
        if not row:
            raise ValueError(f"Missing ticket {ticket_id}")
        market_id, selection, stake, existing_lock_time, operator_id = row
        if existing_lock_time is not None:
            raise ValueError(f"Ticket {ticket_id} is already locked at {existing_lock_time}")

        ev_start = cur.execute(
            "SELECT event_start_utc FROM market WHERE market_id = ?", (market_id,)
        ).fetchone()[0]
        lock_time = now_utc()
        if ev_start is not None and not (lock_time < ev_start):
            raise ValueError(
                f"lock_time_utc ({lock_time}) must be strictly before event_start_utc ({ev_start})"
            )

        started = cur.execute(
            """SELECT l.ticket_leg_id, m.event_start_utc
               FROM ticket_leg l JOIN market m ON m.market_id = l.market_id
               WHERE l.ticket_id = ? AND m.event_start_utc IS NOT NULL
                 AND m.event_start_utc <= ?""",
            (ticket_id, lock_time),
        ).fetchone()
        if started:
            raise ValueError(
                f"Leg '{started[0]}' market started at {started[1]}, at or before lock time {lock_time}"
            )

        last = cur.execute(
            "SELECT chain_seq, lock_hash FROM trial_ticket WHERE chain_seq IS NOT NULL ORDER BY chain_seq DESC LIMIT 1"
        ).fetchone()
        seq = 1 if last is None else last[0] + 1
        prev_hash = GENESIS_HASH if last is None else last[1]
        price_str = f"{price_taken:.2f}"
        stake_str = f"{stake:.2f}"
        lhash = sha256(
            f"{ticket_id}|{selection}|{market_id}|{operator_id}|{price_str}|{stake_str}|{lock_time}|{prev_hash}"
        )
        cur.execute(
            """UPDATE trial_ticket
               SET chain_seq=?, prev_hash=?, lock_hash=?, price_taken=?, lock_time_utc=?, event_start_utc=?
               WHERE ticket_id=?""",
            (seq, prev_hash, lhash, price_taken, lock_time, ev_start, ticket_id),
        )
        cur.execute("COMMIT")
        return {"chain_seq": seq, "prev_hash": prev_hash, "lock_hash": lhash}
    except Exception:
        cur.execute("ROLLBACK")
        raise
    finally:
        conn.isolation_level = prev_isolation


def _refresh_trial_state(cur: sqlite3.Cursor) -> None:
    unconfirmed = cur.execute(
        "SELECT COUNT(*) FROM trial_result WHERE confirm_status = 'UNCONFIRMED' AND superseded_by IS NULL"
    ).fetchone()[0]
    confirmed = cur.execute(
        "SELECT COUNT(*) FROM trial_result WHERE confirm_status = 'CONFIRMED' AND superseded_by IS NULL"
    ).fetchone()[0]
    current_state = cur.execute("SELECT state FROM trial WHERE trial_id = 1").fetchone()[0]
    new_state = "OPEN" if (current_state == "PENDING" and confirmed >= 1) else current_state
    cur.execute(
        "UPDATE trial SET state = ?, unconfirmed_count = ? WHERE trial_id = 1",
        (new_state, unconfirmed),
    )


def close_trial(conn: sqlite3.Connection) -> dict:
    cur = conn.cursor()
    current_state = cur.execute("SELECT state FROM trial WHERE trial_id = 1").fetchone()[0]
    if current_state != "OPEN":
        raise ValueError(f"close_trial requires state 'OPEN', got '{current_state}'")

    cur.execute("UPDATE trial SET state = 'TRIAL_CLOSED' WHERE trial_id = 1")
    cur.execute(
        """UPDATE trial_ticket
           SET in_carry_list = 1
           WHERE market_type = 'FUTURES'
             AND lock_time_utc IS NOT NULL
             AND NOT EXISTS (
                 SELECT 1 FROM trial_result r
                 WHERE r.ticket_id = trial_ticket.ticket_id
                   AND r.superseded_by IS NULL
             )"""
    )
    carry_count = cur.rowcount
    conn.commit()
    return {"state": "TRIAL_CLOSED", "carry_list_marked": carry_count}


def _settle_ticket_in_tx(
    cur: sqlite3.Cursor,
    result_id: str,
    ticket_id: str,
    outcome: str,
    official_source_url: str,
    entered_by: str,
    void_reason: str | None = None,
    confirmed_by: str | None = None,
    supersedes: str | None = None,
) -> dict:
    # An UNSETTLED parent result is the live result; resolving it requires supersedes.
    row = cur.execute(
        """SELECT t.market_type, t.lock_hash, m.sport
           FROM trial_ticket t
           JOIN market m ON m.market_id = t.market_id
           WHERE t.ticket_id = ?""",
        (ticket_id,),
    ).fetchone()
    if not row:
        raise ValueError(f"Missing ticket {ticket_id}")
    market_type, lock_hash, sport = row
    if not lock_hash:
        raise ValueError(f"Ticket {ticket_id} is not locked")

    existing = cur.execute(
        "SELECT result_id FROM trial_result WHERE ticket_id = ? AND superseded_by IS NULL",
        (ticket_id,),
    ).fetchone()
    if supersedes is None:
        if existing is not None:
            raise ValueError(
                f"Active non-superseded result '{existing[0]}' already exists for ticket '{ticket_id}'"
            )
    else:
        if existing is None or existing[0] != supersedes:
            raise ValueError(
                f"Correction must supersede the active result for ticket '{ticket_id}'"
            )

    _validate_authority_url(cur, sport, market_type, official_source_url)

    entered_at = now_utc()
    settlement_hash = sha256(
        f"{lock_hash}|{outcome}|{official_source_url}|{entered_by}|{entered_at}"
    )

    if confirmed_by is not None:
        if confirmed_by == entered_by:
            raise ValueError("confirmed_by must differ from entered_by")
        confirm_status = "CONFIRMED"
        confirmed_at = now_utc()
        confirm_hash = sha256(f"{settlement_hash}|{confirmed_by}|{confirmed_at}")
    else:
        confirm_status = "UNCONFIRMED"
        confirmed_at = None
        confirm_hash = None

    cur.execute(
        """INSERT INTO trial_result
           (result_id, ticket_id, market_type, outcome, void_reason, official_source_url,
            entered_by, entered_at_utc, confirm_status, confirmed_by, confirmed_at_utc,
            settlement_hash, confirm_hash, supersedes)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            result_id,
            ticket_id,
            market_type,
            outcome,
            void_reason,
            official_source_url,
            entered_by,
            entered_at,
            confirm_status,
            confirmed_by,
            confirmed_at,
            settlement_hash,
            confirm_hash,
            supersedes,
        ),
    )
    if supersedes is not None:
        cur.execute(
            "UPDATE trial_result SET superseded_by = ? WHERE result_id = ?",
            (result_id, supersedes),
        )
    cur.execute(
        "UPDATE trial_ticket SET in_carry_list = 0 WHERE ticket_id = ?",
        (ticket_id,),
    )
    _refresh_trial_state(cur)
    return {
        "result_id": result_id,
        "confirm_status": confirm_status,
        "settlement_hash": settlement_hash,
        "confirm_hash": confirm_hash,
        "supersedes": supersedes,
    }


def settle_ticket(
    conn: sqlite3.Connection,
    result_id: str,
    ticket_id: str,
    outcome: str,
    official_source_url: str,
    entered_by: str,
    void_reason: str | None = None,
    confirmed_by: str | None = None,
    supersedes: str | None = None,
) -> dict:
    prev_isolation = conn.isolation_level
    conn.isolation_level = None
    cur = conn.cursor()
    cur.execute("BEGIN IMMEDIATE")
    try:
        res = _settle_ticket_in_tx(
            cur=cur,
            result_id=result_id,
            ticket_id=ticket_id,
            outcome=outcome,
            official_source_url=official_source_url,
            entered_by=entered_by,
            void_reason=void_reason,
            confirmed_by=confirmed_by,
            supersedes=supersedes,
        )
        cur.execute("COMMIT")
        return res
    except Exception:
        cur.execute("ROLLBACK")
        raise
    finally:
        conn.isolation_level = prev_isolation


def confirm_result(conn: sqlite3.Connection, result_id: str, confirmed_by: str) -> dict:
    prev_isolation = conn.isolation_level
    conn.isolation_level = None
    cur = conn.cursor()
    cur.execute("BEGIN IMMEDIATE")
    try:
        row = cur.execute(
            """SELECT entered_by, confirm_status, superseded_by, settlement_hash
               FROM trial_result WHERE result_id = ?""",
            (result_id,),
        ).fetchone()
        if not row:
            raise ValueError(f"Missing result {result_id}")
        entered_by, status, superseded_by, settlement_hash = row
        if superseded_by is not None:
            raise ValueError(f"Result {result_id} has been superseded")
        if status == "CONFIRMED":
            raise ValueError(f"Result {result_id} is already confirmed")
        if confirmed_by == entered_by:
            raise ValueError("confirmed_by must differ from entered_by")
        confirmed_at = now_utc()
        confirm_hash = sha256(f"{settlement_hash}|{confirmed_by}|{confirmed_at}")
        cur.execute(
            """UPDATE trial_result SET confirm_status = 'CONFIRMED', confirmed_by = ?,
               confirmed_at_utc = ?, confirm_hash = ? WHERE result_id = ?""",
            (confirmed_by, confirmed_at, confirm_hash, result_id),
        )
        _refresh_trial_state(cur)
        cur.execute("COMMIT")
        return {"result_id": result_id, "confirm_status": "CONFIRMED", "confirm_hash": confirm_hash}
    except Exception:
        cur.execute("ROLLBACK")
        raise
    finally:
        conn.isolation_level = prev_isolation


def settle_multi_ticket(
    conn: sqlite3.Connection,
    result_id: str,
    ticket_id: str,
    leg_outcomes: list[dict],
    official_source_url: str,
    entered_by: str,
    confirmed_by: str | None = None,
    supersedes: str | None = None,
) -> dict:
    prev_isolation = conn.isolation_level
    conn.isolation_level = None
    cur = conn.cursor()
    cur.execute("BEGIN IMMEDIATE")
    try:
        trow = cur.execute(
            """SELECT t.stake, o.commission_rate
               FROM trial_ticket t
               JOIN operator_registry o ON o.operator_id = t.operator_id
               WHERE t.ticket_id = ?""",
            (ticket_id,),
        ).fetchone()
        if not trow:
            raise ValueError(f"Missing ticket {ticket_id}")
        stake, commission_rate = trow[0], float(trow[1])

        db_legs = cur.execute(
            """SELECT l.ticket_leg_id, l.market_type, l.odds, m.sport
               FROM ticket_leg l
               JOIN market m ON m.market_id = l.market_id
               WHERE l.ticket_id = ?""",
            (ticket_id,),
        ).fetchall()
        if not db_legs:
            raise ValueError(f"No ticket_leg rows found for ticket '{ticket_id}'")

        valid_leg_ids = {row[0] for row in db_legs}
        supplied_leg_ids = {item["ticket_leg_id"] for item in leg_outcomes}
        unknown_legs = supplied_leg_ids - valid_leg_ids
        if unknown_legs:
            raise ValueError(
                f"Unknown ticket_leg_id(s) for ticket '{ticket_id}': {sorted(unknown_legs)}"
            )

        leg_map = {item["ticket_leg_id"]: item for item in leg_outcomes}
        rollup_input: list[dict] = []
        for ticket_leg_id, leg_mtype, odds, sport in db_legs:
            if ticket_leg_id not in leg_map:
                raise ValueError(f"Missing outcome for ticket_leg_id '{ticket_leg_id}'")
            item = leg_map[ticket_leg_id]
            leg_url = item.get("official_source_url", official_source_url)
            _validate_authority_url(cur, sport, leg_mtype, leg_url)
            rollup_input.append(
                {
                    "ticket_leg_id": ticket_leg_id,
                    "market_type": leg_mtype,
                    "odds": odds,
                    "outcome": item["outcome"],
                    "void_reason": item.get("void_reason"),
                    "official_source_url": leg_url,
                }
            )

        rolled = settle_multi(rollup_input, stake=stake, commission_rate=commission_rate)
        parent = _settle_ticket_in_tx(
            cur=cur,
            result_id=result_id,
            ticket_id=ticket_id,
            outcome=rolled["outcome"],
            official_source_url=official_source_url,
            entered_by=entered_by,
            void_reason=rolled.get("void_reason"),
            confirmed_by=confirmed_by,
            supersedes=supersedes,
        )

        settled_at = now_utc()
        for idx, leg in enumerate(rollup_input, start=1):
            cur.execute(
                """INSERT INTO trial_result_leg
                   (leg_id, result_id, ticket_leg_id, market_type, outcome, void_reason, official_source_url, settled_at_utc)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    f"{result_id}_L{idx}",
                    result_id,
                    leg["ticket_leg_id"],
                    leg["market_type"],
                    leg["outcome"],
                    leg["void_reason"],
                    leg["official_source_url"],
                    settled_at,
                ),
            )
        cur.execute(
            "UPDATE trial_ticket SET in_carry_list = 0 WHERE ticket_id = ?",
            (ticket_id,),
        )
        cur.execute("COMMIT")
        return {**parent, **rolled}
    except Exception:
        cur.execute("ROLLBACK")
        raise
    finally:
        conn.isolation_level = prev_isolation


def monthly_reset(conn: sqlite3.Connection, current_month_utc: str | None = None) -> bool:
    current_month = month_utc() if current_month_utc is None else current_month_utc
    cur = conn.cursor()
    last_reset_month = cur.execute(
        "SELECT last_reset_month_utc FROM quote_governor WHERE id = 1"
    ).fetchone()[0]
    if last_reset_month != current_month:
        cur.execute(
            """UPDATE quote_governor
               SET credits_remaining = 500,
                   hard_stop = 0,
                   cycle_missed_count = 0,
                   last_reset_month_utc = ?
               WHERE id = 1""",
            (current_month,),
        )
        conn.commit()
        return True
    return False


def check_governor_and_poll(
    conn: sqlite3.Connection,
    fetch_fn,
    now_epoch: float | None = None,
    monthly_credits: int = 500,
) -> str:
    now_epoch = time.time() if now_epoch is None else now_epoch
    today = today_utc()
    monthly_reset(conn)
    cur = conn.cursor()
    credits, used_today, daily_budget, last_reset, last_poll, hard_stop = cur.execute(
        """SELECT credits_remaining, daily_cycles_used, daily_budget,
                  last_reset_date_utc, last_poll_epoch, hard_stop
           FROM quote_governor WHERE id = 1"""
    ).fetchone()

    if last_reset != today:
        used_today = 0
        last_reset = today
        cur.execute(
            "UPDATE quote_governor SET daily_cycles_used = 0, last_reset_date_utc = ? WHERE id = 1",
            (today,),
        )
        conn.commit()

    backstop_floor = int(monthly_credits * 0.20)
    if hard_stop or credits <= backstop_floor:
        cur.execute("UPDATE quote_governor SET hard_stop = 1 WHERE id = 1")
        conn.commit()
        return "WARN:HARD_STOP_80_PERCENT"

    if used_today >= daily_budget:
        return "SKIP:DAILY_BUDGET_REACHED"

    if last_poll > 0 and (now_epoch - last_poll) < 1800:
        return "SKIP:SPACING_30MIN"

    try:
        status_code = fetch_fn()
    except urllib.error.URLError as exc:
        cur.execute(
            "UPDATE quote_governor SET last_poll_epoch = ?, cycle_missed_count = cycle_missed_count + 1 WHERE id = 1",
            (now_epoch,),
        )
        conn.commit()
        return f"RED:TRANSPORT_ERROR:{exc.reason}"
    except Exception as exc:
        cur.execute(
            "UPDATE quote_governor SET last_poll_epoch = ?, cycle_missed_count = cycle_missed_count + 1 WHERE id = 1",
            (now_epoch,),
        )
        conn.commit()
        return f"RED:TRANSPORT_ERROR:{exc}"

    if status_code == 402:
        cur.execute(
            "UPDATE quote_governor SET last_poll_epoch = ?, cycle_missed_count = cycle_missed_count + 1 WHERE id = 1",
            (now_epoch,),
        )
        conn.commit()
        return "CRITICAL:HTTP_402:MISSED"
    if status_code == 0 or status_code >= 500:
        cur.execute(
            "UPDATE quote_governor SET last_poll_epoch = ?, cycle_missed_count = cycle_missed_count + 1 WHERE id = 1",
            (now_epoch,),
        )
        conn.commit()
        return f"RED:HTTP_{status_code}"

    new_credits = max(0, credits - 1)
    new_hard_stop = 1 if new_credits <= backstop_floor else 0
    cur.execute(
        """UPDATE quote_governor
           SET credits_remaining = ?, daily_cycles_used = ?, last_poll_epoch = ?, hard_stop = ?
           WHERE id = 1""",
        (new_credits, used_today + 1, now_epoch, new_hard_stop),
    )
    conn.commit()
    return "OK"


def settle_multi(legs: list[dict], stake: float, commission_rate: float = 0.0) -> dict:
    if not legs:
        raise ValueError("settle_multi requires at least one leg")
    non_void = [l for l in legs if l["outcome"] != "VOID"]
    if not non_void:
        return {
            "outcome": "VOID",
            "void_reason": legs[0].get("void_reason", "ABANDONED"),
            "return": round(stake, 2),
            "net": 0.00,
        }
    if any(l["outcome"] == "UNSETTLED" for l in non_void):
        return {"outcome": "UNSETTLED", "return": None, "net": None}
    if any(l["outcome"] == "LOSS" for l in non_void):
        return {"outcome": "LOSS", "return": 0.00, "net": round(-stake, 2)}
    gross = 1.0
    for l in non_void:
        gross *= l["odds"]
    net_price = 1.0 + (gross - 1.0) * (1.0 - commission_rate)
    payout = round(stake * net_price, 2)
    return {"outcome": "WIN", "return": payout, "net": round(payout - stake, 2)}


def run_tests():
    tmp = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
    tmp.close()
    conn = sqlite3.connect(tmp.name)
    apply_migrations(conn)
    cur = conn.cursor()

    mig = cur.execute("SELECT version FROM schema_migrations WHERE version = 1").fetchone()
    assert mig == (1,), "schema_migrations not written on apply"

    cur.execute(
        "INSERT INTO operator_registry (operator_id, health, commission_rate, supports_multis, preferred_singles) "
        "VALUES ('op_test','UNVERIFIED','0.00',1,0)"
    )

    try:
        close_trial(conn)
        raise AssertionError("close_trial should reject closing from PENDING")
    except ValueError:
        pass

    cur.execute(
        "INSERT INTO market (market_id, sport, market_type, event_start_utc) VALUES ('M1','TB','MATCH','2099-12-26T05:00:00Z')"
    )
    try:
        cur.execute(
            "INSERT INTO trial_ticket (ticket_id, market_id, market_type, selection, stake, operator_id) VALUES ('T_ZERO','M1','MATCH','H1',0.0,'op_test')"
        )
        raise AssertionError("CHECK (stake > 0) failed")
    except sqlite3.IntegrityError:
        pass

    try:
        cur.execute(
            "INSERT INTO trial_ticket (ticket_id, market_id, market_type, selection, stake, operator_id) VALUES ('T_BAD','M1','FUTURES','H1',10.0,'op_test')"
        )
        raise AssertionError("Trigger failed to reject mismatched trial_ticket.market_type")
    except sqlite3.IntegrityError:
        pass

    cur.execute(
        "INSERT INTO trial_ticket (ticket_id, market_id, market_type, selection, stake, operator_id) VALUES ('T1','M1','MATCH','H1',10.0,'op_test')"
    )

    try:
        cur.execute("UPDATE market SET market_type='FUTURES' WHERE market_id='M1'")
        raise AssertionError("Trigger failed to block market.market_type change")
    except sqlite3.IntegrityError:
        pass

    try:
        cur.execute("UPDATE trial_ticket SET market_type='FUTURES' WHERE ticket_id='T1'")
        raise AssertionError("Trigger failed to block trial_ticket.market_type change")
    except sqlite3.IntegrityError:
        pass

    try:
        lock_ticket(conn, "T1", 1.0)
        raise AssertionError("price_taken <= 1.0 should be rejected")
    except ValueError:
        pass

    lock1 = lock_ticket(conn, "T1", 2.5)
    assert lock1["chain_seq"] == 1

    try:
        lock_ticket(conn, "T1", 3.0)
        raise AssertionError("Re-locking already locked ticket should fail")
    except ValueError:
        pass

    cur.execute(
        "INSERT INTO market (market_id, sport, market_type, event_start_utc) VALUES ('M_PAST','TB','MATCH','2020-01-01T00:00:00Z')"
    )
    cur.execute(
        "INSERT INTO trial_ticket (ticket_id, market_id, market_type, selection, stake, operator_id) VALUES ('T_PAST','M_PAST','MATCH','H1',10.0,'op_test')"
    )
    try:
        lock_ticket(conn, "T_PAST", 2.5)
        raise AssertionError("Lock after event_start_utc should fail")
    except ValueError:
        pass

    try:
        cur.execute("INSERT INTO market (market_id, sport, market_type) VALUES ('F_BAD','AFL','FUTURES')")
        raise AssertionError("CHECK failed on FUTURES missing scheduled_conclusion_utc")
    except sqlite3.IntegrityError:
        pass

    try:
        settle_ticket(conn, "R_BAD_URL", "T1", "WIN", "https://example.com/r1", "op1")
        raise AssertionError("Mismatched official_source_url should be rejected")
    except ValueError:
        pass

    try:
        settle_ticket(conn, "R_BAD_VOID", "T1", "VOID", "https://racingwa.com.au/r1", "op1", void_reason=None)
        raise AssertionError("NULL-safe VOID CHECK failed")
    except sqlite3.IntegrityError:
        pass

    s1 = settle_ticket(conn, "R1", "T1", "WIN", "https://racingwa.com.au/r1", "op1")
    assert s1["confirm_status"] == "UNCONFIRMED"
    assert cur.execute("SELECT state, unconfirmed_count FROM trial WHERE trial_id=1").fetchone() == ("PENDING", 1)

    try:
        settle_ticket(conn, "R1_DUP", "T1", "LOSS", "https://racingwa.com.au/r1", "op1")
        raise AssertionError("Duplicate non-superseded result should be rejected")
    except ValueError:
        pass

    s1c = settle_ticket(conn, "R1_CORR", "T1", "LOSS", "https://racingwa.com.au/r1", "op1", supersedes="R1")
    assert s1c["supersedes"] == "R1"
    assert cur.execute("SELECT superseded_by FROM trial_result WHERE result_id='R1'").fetchone() == ("R1_CORR",)
    assert cur.execute("SELECT supersedes FROM trial_result WHERE result_id='R1_CORR'").fetchone() == ("R1",)

    cur.execute(
        "INSERT INTO trial_ticket (ticket_id, market_id, market_type, selection, stake, operator_id) VALUES ('T2','M1','MATCH','H2',10.0,'op_test')"
    )
    lock_ticket(conn, "T2", 3.0)
    s2 = settle_ticket(conn, "R2", "T2", "LOSS", "https://racingwa.com.au/r2", "op1", confirmed_by="op2")
    assert s2["confirm_status"] == "CONFIRMED"
    assert cur.execute("SELECT state, unconfirmed_count FROM trial WHERE trial_id=1").fetchone() == ("OPEN", 1)

    try:
        settle_multi([], stake=10.0)
        raise AssertionError("Empty legs list should raise ValueError")
    except ValueError:
        pass

    cur.execute(
        "INSERT INTO trial_ticket (ticket_id, market_id, market_type, selection, stake, operator_id) VALUES ('T_MULTI','M1','MATCH','MULTI',20.0,'op_test')"
    )
    lock_ticket(conn, "T_MULTI", 4.0)
    cur.execute(
        "INSERT INTO ticket_leg (ticket_leg_id, ticket_id, market_id, market_type, selection, odds) VALUES ('ML1','T_MULTI','M1','MATCH','H1',2.5)"
    )
    cur.execute(
        "INSERT INTO ticket_leg (ticket_leg_id, ticket_id, market_id, market_type, selection, odds) VALUES ('ML2','T_MULTI','M1','MATCH','H2',2.0)"
    )

    try:
        settle_multi_ticket(
            conn,
            "R_MUNK",
            "T_MULTI",
            [
                {"ticket_leg_id": "ML1", "outcome": "VOID", "void_reason": "ABANDONED"},
                {"ticket_leg_id": "ML2", "outcome": "VOID", "void_reason": "POSTPONED"},
                {"ticket_leg_id": "UNKNOWN_LEG", "outcome": "WIN"},
            ],
            "https://racingwa.com.au/r1",
            "op1",
        )
        raise AssertionError("Unknown ticket_leg_id should be rejected")
    except ValueError:
        pass

    try:
        settle_multi_ticket(
            conn,
            "R_MBAD",
            "T_MULTI",
            [
                {"ticket_leg_id": "ML1", "outcome": "VOID", "void_reason": "ABANDONED", "official_source_url": "https://bad.example/r1"},
                {"ticket_leg_id": "ML2", "outcome": "VOID", "void_reason": "POSTPONED", "official_source_url": "https://racingwa.com.au/r2"},
            ],
            "https://racingwa.com.au/r1",
            "op1",
        )
        raise AssertionError("Invalid leg official_source_url should be rejected")
    except ValueError:
        pass

    mt = settle_multi_ticket(
        conn,
        "R_MULTI",
        "T_MULTI",
        [
            {"ticket_leg_id": "ML1", "outcome": "VOID", "void_reason": "ABANDONED", "official_source_url": "https://racingwa.com.au/r1"},
            {"ticket_leg_id": "ML2", "outcome": "VOID", "void_reason": "POSTPONED", "official_source_url": "https://racingwa.com.au/r2"},
        ],
        "https://racingwa.com.au/r1",
        "op1",
        confirmed_by="op2",
    )
    assert mt["outcome"] == "VOID" and mt["return"] == 20.0 and mt["net"] == 0.00, mt
    assert cur.execute("SELECT COUNT(*) FROM trial_result_leg WHERE result_id='R_MULTI'").fetchone() == (2,)

    mv = settle_multi(
        [
            {"outcome": "VOID", "odds": 2.0, "void_reason": "ABANDONED"},
            {"outcome": "VOID", "odds": 3.0, "void_reason": "POSTPONED"},
        ],
        stake=25.0,
    )
    assert mv["outcome"] == "VOID" and mv["return"] == 25.0 and mv["net"] == 0.00, mv

    cur.execute(
        "INSERT INTO market (market_id, sport, market_type, scheduled_conclusion_utc) VALUES ('F1','AFL','FUTURES','2027-09-30T10:00:00Z')"
    )
    cur.execute(
        "INSERT INTO trial_ticket (ticket_id, market_id, market_type, selection, stake, operator_id) VALUES ('T_FUT','F1','FUTURES','LIONS',50.0,'op_test')"
    )
    lock_ticket(conn, "T_FUT", 5.0)
    closed = close_trial(conn)
    assert closed["state"] == "TRIAL_CLOSED" and closed["carry_list_marked"] == 1
    assert cur.execute("SELECT in_carry_list FROM trial_ticket WHERE ticket_id='T_FUT'").fetchone() == (1,)
    try:
        close_trial(conn)
        raise AssertionError("Second close_trial should be rejected")
    except ValueError:
        pass

    settle_ticket(conn, "R_FUT", "T_FUT", "WIN", "https://afl.com.au/results/2027", "op1", confirmed_by="op2")
    assert cur.execute("SELECT in_carry_list FROM trial_ticket WHERE ticket_id='T_FUT'").fetchone() == (0,)

    base_epoch = 1_700_000_000.0
    assert check_governor_and_poll(conn, lambda: 200, now_epoch=base_epoch) == "OK"
    assert check_governor_and_poll(conn, lambda: 200, now_epoch=base_epoch + 60) == "SKIP:SPACING_30MIN"
    assert check_governor_and_poll(conn, lambda: 402, now_epoch=base_epoch + 1800) == "CRITICAL:HTTP_402:MISSED"
    assert check_governor_and_poll(conn, lambda: 503, now_epoch=base_epoch + 3600) == "RED:HTTP_503"
    assert check_governor_and_poll(conn, lambda: 0, now_epoch=base_epoch + 5400) == "RED:HTTP_0"
    assert cur.execute("SELECT cycle_missed_count, last_poll_epoch FROM quote_governor WHERE id = 1").fetchone() == (
        3,
        base_epoch + 5400,
    )
    cur.execute("UPDATE quote_governor SET credits_remaining = 100, hard_stop = 0 WHERE id = 1")
    conn.commit()
    assert check_governor_and_poll(conn, lambda: 200, now_epoch=base_epoch + 7200) == "WARN:HARD_STOP_80_PERCENT"

    cur.execute("UPDATE quote_governor SET credits_remaining = 500, hard_stop = 0 WHERE id = 1")
    conn.commit()
    def raise_url_error():
        raise urllib.error.URLError("network unreachable")
    res = check_governor_and_poll(conn, raise_url_error, now_epoch=base_epoch + 9000)
    assert res.startswith("RED:TRANSPORT_ERROR"), res
    assert cur.execute("SELECT cycle_missed_count, last_poll_epoch FROM quote_governor WHERE id = 1").fetchone() == (
        4,
        base_epoch + 9000,
    )

    cur.execute("UPDATE quote_governor SET credits_remaining = 50, hard_stop = 1, cycle_missed_count = 7 WHERE id = 1")
    conn.commit()
    assert monthly_reset(conn, current_month_utc="2027-01") is True
    assert cur.execute(
        "SELECT credits_remaining, hard_stop, cycle_missed_count, last_reset_month_utc FROM quote_governor WHERE id = 1"
    ).fetchone() == (500, 0, 0, "2027-01")

    conn.close()
    os.unlink(tmp.name)
    print(
        "LOCAL TESTS PASSED: apply_migrations list+tx, CHECK (stake > 0), triggers, hash chain lock, "
        "settle_ticket, duplicate reject, supersession, settle_multi_ticket single-tx + unknown leg reject, "
        "leg URL validation, TRIAL_CLOSED state gate + carry list clear on settle, empty legs guard, "
        "all-void multi, governor cycle_missed_count (402/5xx/0/URLError) + last_poll_epoch, "
        "and monthly_reset."
    )


if __name__ == "__main__":
    run_tests()