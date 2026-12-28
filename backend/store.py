"""The AI engine's tables on SQLite (migration 007 is the Postgres copy)."""
import re
from pathlib import Path

import db

SQL = Path(__file__).parent.parent / "migrations" / "007_agents.sql"


def create(conn):
    text = re.sub(r"(?m)^--.*$", "", SQL.read_text()).replace("__SCHEMA__.", "")
    for statement in text.split(";"):
        if statement.strip().startswith("CREATE TABLE"):
            conn.execute(statement)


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
