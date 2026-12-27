"""Database setup around engine.py, which is committed unmodified."""
import os
import sqlite3

import engine
from operators import OPERATORS


def connect():
    conn = sqlite3.connect(os.getenv("JEDI_PHASE4_DB", engine.DB_PATH), timeout=10)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def operator_id(name):
    return name.lower().replace(" ", "_")


def init_db():
    conn = connect()
    try:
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
                               ("gates_flags", "TEXT")):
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
    finally:
        conn.close()
