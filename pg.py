"""A sqlite3-shaped connection over Postgres, so engine.py runs unmodified.

Only the SQL this app uses is translated. Errors the app catches as
sqlite3.IntegrityError are raised as that.
"""
import os
import re
import sqlite3
import time
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).with_name("migrations")
WRITE_LOCK = 7141  # one writer at a time, as with SQLite
KEYS = {"quote": ("ticket_id",), "runner": ("market_id", "selection_id")}


def schema():
    name = os.getenv("DB_SCHEMA") or "bettruth"
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
        raise ValueError("DB_SCHEMA must be lower-case letters, digits and _")
    return name


def translate(sql, params):
    """One SQLite statement as Postgres."""
    tail = ""
    if re.match(r"\s*INSERT OR IGNORE\b", sql, re.I):
        sql, tail = re.sub(r"INSERT OR IGNORE", "INSERT", sql, count=1, flags=re.I), " ON CONFLICT DO NOTHING"
    replace = re.match(r"\s*INSERT OR REPLACE INTO (\w+)\s*(?:\(([^)]*)\))?", sql, re.I)
    if replace:
        table, listed = replace.group(1), replace.group(2)
        columns = ([c.strip() for c in listed.split(",")] if listed
                   else ["ticket_id", "fused_price", "fetched_at_utc"])
        sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns if c not in KEYS[table])
        sql = re.sub(r"INSERT OR REPLACE", "INSERT", sql, count=1, flags=re.I)
        tail = f" ON CONFLICT ({', '.join(KEYS[table])}) DO UPDATE SET {sets}"
    if params:
        sql = sql.replace("%", "%%")
        sql = (re.sub(r"(?<!:):(\w+)", r"%(\1)s", sql) if isinstance(params, dict)
               else sql.replace("?", "%s"))
    return sql + tail


def _value(value):
    return int(value) if isinstance(value, bool) else value


def _adapt(params):
    if isinstance(params, dict):
        return {k: _value(v) for k, v in params.items()}
    return [_value(v) for v in params] if params else None


class Cursor:
    def __init__(self, conn):
        self.conn, self.raw = conn, conn.raw.cursor()

    def execute(self, sql, params=()):
        word = sql.lstrip().split(None, 1)[0].upper()
        try:
            if word == "BEGIN":  # BEGIN IMMEDIATE / EXCLUSIVE
                self.conn.begin()
            elif word in ("COMMIT", "ROLLBACK"):
                self.raw.execute(word)
            else:
                if word in ("INSERT", "UPDATE", "DELETE"):
                    self.conn.begin()
                self.raw.execute(translate(sql, params), _adapt(params))
        except (psycopg.IntegrityError, psycopg.DataError) as exc:
            raise sqlite3.IntegrityError(exc.diag.message_primary or type(exc).__name__) from None
        return self

    def executemany(self, sql, rows):
        rows = list(rows)
        if not rows:
            return self
        if sql.lstrip().split(None, 1)[0].upper() in ("INSERT", "UPDATE", "DELETE"):
            self.conn.begin()
        try:  # psycopg sends these down one pipeline
            self.raw.executemany(translate(sql, rows[0]), [_adapt(row) for row in rows])
        except (psycopg.IntegrityError, psycopg.DataError) as exc:
            raise sqlite3.IntegrityError(exc.diag.message_primary or type(exc).__name__) from None
        return self

    def fetchone(self):
        return self.raw.fetchone()

    def fetchall(self):
        return self.raw.fetchall()

    def __iter__(self):
        return iter(self.raw.fetchall())

    @property
    def rowcount(self):
        return self.raw.rowcount

    @property
    def description(self):
        return self.raw.description


class Connection:
    isolation_level = ""  # engine.py sets this; transactions are handled here

    def __init__(self, target, keep=False):
        """target is a connection string, or a dict of psycopg connect arguments.
        A kept connection survives close(), which only drops an open transaction."""
        self.keep, self.checked = keep, time.monotonic()
        url, parts = ("", target) if isinstance(target, dict) else (target, {})
        try:
            self.raw = psycopg.connect(url, autocommit=True, connect_timeout=10, **parts)
        except psycopg.Error as exc:  # the text could echo the connection string
            hint = ": wrong database password" if "password authentication failed" in str(exc) else ""
            raise RuntimeError(f"Postgres connect failed ({type(exc).__name__}){hint}") from None
        self.raw.execute(f"SET search_path TO {schema()}")
        self.raw.execute("SET lock_timeout = '15s'")  # a stuck writer fails loudly

    def begin(self):
        if self.raw.info.transaction_status == psycopg.pq.TransactionStatus.IDLE:
            self.raw.execute("BEGIN")
            self.raw.execute("SELECT pg_advisory_xact_lock(%s)", (WRITE_LOCK,))

    def cursor(self):
        return Cursor(self)

    def execute(self, sql, params=()):
        return Cursor(self).execute(sql, params)

    def executemany(self, sql, rows):
        return Cursor(self).executemany(sql, rows)

    def commit(self):
        if self.raw.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            self.raw.execute("COMMIT")

    def rollback(self):
        if self.raw.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            self.raw.execute("ROLLBACK")

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        self.rollback() if kind else self.commit()
        return False

    def alive(self):
        """One round trip. A connection the server dropped is replaced."""
        try:
            self.raw.execute("SELECT 1")
            return True
        except psycopg.Error:
            self.raw.close()
            return False

    def close(self):
        if not self.keep:
            self.raw.close()
            return
        try:
            self.rollback()
        except psycopg.Error:
            self.raw.close()

    def migrate(self):
        """Apply the numbered files in order. All are safe to run again."""
        with self.raw.transaction():
            self.raw.execute("SELECT pg_advisory_xact_lock(%s)", (WRITE_LOCK,))
            for path in sorted(MIGRATIONS.glob("*.sql")):
                sql = path.read_text(encoding="utf-8").replace("__SCHEMA__", schema())
                head, _, rest = sql.partition("REVOKE ALL")
                self.raw.execute(head)
                self.raw.execute(f"SET LOCAL search_path TO {schema()}")
                self.raw.execute("REVOKE ALL" + rest)
