"""The AI engine's tables on SQLite (migration 007 is the Postgres copy)."""
import re
from pathlib import Path

import db

FILES = [Path(__file__).parent.parent / "migrations" / n for n in ("007_agents.sql", "008_tracks.sql", "010_evidence.sql", "011_afl.sql", "012_ai_engine.sql", "013_history_pick.sql", "014_forecasts.sql", "015_paper.sql", "016_league.sql")]


def create(conn):
    for path in FILES:
        text = re.sub(r"(?m)^--.*$", "", path.read_text()).replace("__SCHEMA__.", "")
        for statement in text.split(";"):
            if statement.strip().startswith("CREATE TABLE"):
                conn.execute(statement)
            elif statement.strip().startswith("CREATE OR REPLACE VIEW"):
                conn.execute(statement.replace("CREATE OR REPLACE VIEW", "CREATE VIEW IF NOT EXISTS"))


def rows(conn, sql, args=()):
    cur = conn.execute(sql, args)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def run(query):
    conn = db.connect()
    try:
        with conn:
            return query(conn)
    finally:
        conn.close()
