"""Database setup around engine.py, which is committed unmodified.

With DATABASE_URL set the app uses Postgres. Without it, SQLite: for local
tests only, since Render's disk is wiped on every deploy.
"""
import os
import sqlite3
import threading
import time

import engine
from operators import OPERATORS
from backend import markets, racing_authorities


TABLES = ("operator_registry", "operator_market_type", "settlement_authority", "market",
          "trial_ticket", "ticket_leg", "trial_result", "trial_result_leg", "trial",
          "quote_governor", "runner", "quote", "quote_history",
          "members", "invite_code", "self_confirm", "schema_migrations",
          "provider_limit", "agent_call", "agent_read", "coach_note", "agent_version",
          "agent_proposal", "shadow_read", "plugin_log", "agent_message", "signal",
          "agent_veto", "field_snapshot", "scratching", "card_note", "fetch_log", "market_state", "competition", "clv_sample", "track", "afl_game", "afl_fetch", "ai_served")


def postgres_target():
    """Where Postgres is, or None for SQLite.

    With DB_HOST set, the password is its own variable (DB_PASSWORD), so nobody
    has to build a connection string by hand. DATABASE_URL is then ignored.
    """
    if os.getenv("DB_HOST"):
        password = os.getenv("DB_PASSWORD", "").strip()
        if not password:
            return None
        return {"host": os.environ["DB_HOST"], "port": int(os.getenv("DB_PORT") or 5432),
                "user": os.getenv("DB_USER") or "postgres", "password": password,
                "dbname": os.getenv("DB_NAME") or "postgres", "sslmode": os.getenv("DB_SSLMODE") or "require"}
    return os.getenv("DATABASE_URL") or None


def backend():
    return "postgres" if postgres_target() else "sqlite"


_kept = threading.local()


def connect():
    if backend() == "postgres":
        import pg
        conn = getattr(_kept, "conn", None)
        if conn is not None and (conn.raw.closed or (time.monotonic() - conn.checked > 30 and not conn.alive())):
            conn = None
        if conn is None:
            conn = _kept.conn = pg.Connection(postgres_target(), keep=True)
        conn.checked = time.monotonic()
        return conn
    conn = sqlite3.connect(os.getenv("JEDI_PHASE4_DB", engine.DB_PATH), timeout=10)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def release():
    """Close this thread's kept connection, before the thread ends."""
    conn = getattr(_kept, "conn", None)
    if conn is not None:
        conn.raw.close()
        _kept.conn = None


def ceiling(limit=24, open_one=None):
    """How many connections the database will hold at once, up to `limit`. All are closed after."""
    if open_one is None:
        if backend() != "postgres":
            return None
        import pg
        open_one = lambda: pg.Connection(postgres_target())
    held, refused = [], None
    try:
        while len(held) < limit:
            held.append(open_one())
    except Exception as exc:  # pg.Connection already strips the connection string
        refused = str(exc)
    finally:
        for conn in held:
            conn.close()
    return len(held), refused


def operator_id(name):
    return name.lower().replace(" ", "_")


def init_db():
    conn = connect()
    try:
        if backend() == "postgres":
            conn.migrate()
            with conn:
                seed_operators(conn)
                markets.seed_authorities(conn)
                racing_authorities.seed(conn)
                from fetcher import WA_VENUES  # fetcher imports this module
                racing_authorities.backfill(conn, WA_VENUES)
                conn.execute("UPDATE quote_governor SET daily_budget = ?", (markets.CYCLES_A_DAY,))
            report(conn)
            return
        engine.apply_migrations(conn)
        with conn:
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_trial_result_ticket_id ON trial_result(ticket_id)"
            )
            # Added outside engine.py. NULL means the ticket was entered by hand.
            columns = [r[1] for r in conn.execute("PRAGMA table_info(trial_ticket)")]
            if "selection_source" not in columns:
                conn.execute("ALTER TABLE trial_ticket ADD COLUMN selection_source TEXT "
                             "CHECK (selection_source IN ('MODEL','FAVOURITE','FUSION'))")
            else:
                sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'trial_ticket'").fetchone()[0]
                if "'FUSION'" not in sql:  # widen the older check, keeping the values
                    for statement in (
                            "ALTER TABLE trial_ticket RENAME COLUMN selection_source TO old_source",
                            "ALTER TABLE trial_ticket ADD COLUMN selection_source TEXT "
                            "CHECK (selection_source IN ('MODEL','FAVOURITE','FUSION'))",
                            "UPDATE trial_ticket SET selection_source = old_source "
                            "WHERE old_source IS NOT NULL",
                            "ALTER TABLE trial_ticket DROP COLUMN old_source"):
                        conn.execute(statement)
            for name, kind in (("confidence", "REAL"), ("floor_price", "REAL"),
                               ("stub", "INTEGER"), ("gates_failed", "TEXT"), ("gates_pick", "TEXT"),
                               ("gates_flags", "TEXT"), ("closing_price", "REAL"),
                               ("agents", "TEXT"), ("veto_reason", "TEXT")):
                if name not in columns:
                    conn.execute(f"ALTER TABLE trial_ticket ADD COLUMN {name} {kind}")
            # Descriptive only: no hash or lock reads these.
            columns = [r[1] for r in conn.execute("PRAGMA table_info(market)")]
            for name in ("venue", "race_no", "market_name"):
                if name not in columns:
                    conn.execute(f"ALTER TABLE market ADD COLUMN {name} TEXT")
            for name, kind in (("distance_m", "INTEGER"), ("race_class", "TEXT")):
                if name not in columns:
                    conn.execute(f"ALTER TABLE market ADD COLUMN {name} {kind}")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS runner (market_id TEXT NOT NULL REFERENCES market, "
                "selection_id INTEGER NOT NULL, saddlecloth INTEGER, name TEXT NOT NULL, "
                "barrier INTEGER, weight REAL, weight_units TEXT, jockey TEXT, form TEXT, "
                "PRIMARY KEY (market_id, selection_id))")
            if "form_record" not in [r[1] for r in conn.execute("PRAGMA table_info(runner)")]:
                conn.execute("ALTER TABLE runner ADD COLUMN form_record TEXT")
            seed_operators(conn)
            markets.seed_authorities(conn)
            racing_authorities.seed(conn)
            # The quote table is otherwise made by the first fetch.
            conn.execute("CREATE TABLE IF NOT EXISTS quote (ticket_id TEXT PRIMARY KEY, "
                         "fused_price REAL NOT NULL, fetched_at_utc TEXT NOT NULL)")
            # One price per runner per fetch cycle (migration 002 on Postgres).
            conn.execute("CREATE TABLE IF NOT EXISTS quote_history (market_id TEXT NOT NULL, "
                         "runner TEXT NOT NULL, price REAL NOT NULL, fetched_at_utc TEXT NOT NULL, "
                         "PRIMARY KEY (market_id, runner, fetched_at_utc))")
            for name in ("lay", "matched"):
                if name not in [r[1] for r in conn.execute("PRAGMA table_info(quote_history)")]:
                    conn.execute(f"ALTER TABLE quote_history ADD COLUMN {name} REAL")
            conn.execute("CREATE TABLE IF NOT EXISTS members (member_id TEXT PRIMARY KEY, "
                         "token_hash TEXT NOT NULL UNIQUE, issued_at_utc TEXT NOT NULL, "
                         "expires_at_utc TEXT NOT NULL, can_settle INTEGER NOT NULL DEFAULT 0)")
            if "owner" not in [r[1] for r in conn.execute("PRAGMA table_info(members)")]:
                conn.execute("ALTER TABLE members ADD COLUMN owner INTEGER NOT NULL DEFAULT 0")
            conn.execute("CREATE TABLE IF NOT EXISTS invite_code (code_hash TEXT PRIMARY KEY, "
                         "member_id TEXT, created_at_utc TEXT NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS self_confirm (result_id TEXT PRIMARY KEY "
                         "REFERENCES trial_result(result_id), member_id TEXT NOT NULL, "
                         "confirmed_at_utc TEXT NOT NULL, confirm_hash TEXT NOT NULL)")
            from backend import store  # the AI engine's tables
            store.create(conn)
            from fetcher import WA_VENUES  # fetcher imports this module
            racing_authorities.backfill(conn, WA_VENUES)
            conn.execute("UPDATE quote_governor SET daily_budget = ?", (markets.CYCLES_A_DAY,))
        report(conn)
    finally:
        conn.close()


def seed_operators(conn):
    for op in OPERATORS:
        oid = operator_id(op["name"])
        conn.execute(
            "INSERT OR IGNORE INTO operator_registry "
            "(operator_id, health, commission_rate, supports_multis, preferred_singles, "
            "deep_link_template, terms_url, verified_by, verified_at, health_checked_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (oid, op["health"], f"{op['commission']:.2f}",
             op["supports_multis"], op["preferred_singles"],
             op["deep_link_template"], op["terms_url"], op["verified_by"],
             op["verified_at"], op["health_checked_at"]),
        )
        for market_type in op["market_types"]:
            conn.execute(
                "INSERT OR IGNORE INTO operator_market_type VALUES (?,?)",
                (oid, market_type),
            )


def row_counts(conn):
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}


def report(conn):
    counts = ", ".join(f"{t} {n}" for t, n in row_counts(conn).items())
    note = "" if backend() == "postgres" else " (no database password or URL set: data is lost on every deploy)"
    print(f"[db] backend={backend()}{note}; rows: {counts}", flush=True)
