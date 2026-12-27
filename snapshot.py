"""Snapshot every table to JSON, and restore one into an isolated database.

    python snapshot.py take FILE
    python snapshot.py restore FILE NEW_TARGET

NEW_TARGET is a new SQLite path, or with DATABASE_URL set a new schema name.
A restore never writes over an existing database. Snapshots hold ledger data:
keep them out of the repo.
"""
import json
import os
import sys
from datetime import datetime, timezone

import db
from views import _rows, verify_chain


def take(conn):
    return {"taken_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "commit": os.getenv("RENDER_GIT_COMMIT", "local")[:7],
            "chain": verify_chain(conn),
            "tables": {t: _rows(conn, f"SELECT * FROM {t}") for t in db.TABLES}}


def restore(snapshot, target):
    """Load into a new database and return (row counts, chain check)."""
    postgres = db.backend() == "postgres"
    name = "DB_SCHEMA" if postgres else "JEDI_PHASE4_DB"
    previous = os.environ.get(name)
    if not postgres and os.path.exists(target):
        raise ValueError(f"{target} already exists")
    os.environ[name] = target
    try:
        if postgres:
            probe = db.connect()
            taken = probe.execute("SELECT 1 FROM information_schema.schemata WHERE schema_name = ?",
                                  (target,)).fetchone()
            probe.close()
            if taken:
                raise ValueError(f"schema {target} already exists")
        db.init_db()
        conn = db.connect()
        try:
            if not postgres:
                conn.execute("PRAGMA foreign_keys = OFF")  # checked below instead
            with conn:
                for table in reversed(db.TABLES):  # only the seed rows of the new database
                    conn.execute(f"DELETE FROM {table}")
                for table in db.TABLES:
                    for row in snapshot["tables"][table]:
                        conn.execute(f"INSERT INTO {table} ({', '.join(row)}) "
                                     f"VALUES ({', '.join('?' * len(row))})", list(row.values()))
                if not postgres and conn.execute("PRAGMA foreign_key_check").fetchall():
                    raise ValueError("snapshot breaks a foreign key")
            return db.row_counts(conn), verify_chain(conn)
        finally:
            conn.close()
    finally:
        if previous is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = previous


def main(args):
    if len(args) == 2 and args[0] == "take":
        conn = db.connect()
        try:
            with open(args[1], "x") as out:
                json.dump(take(conn), out, indent=1)
        finally:
            conn.close()
    elif len(args) == 3 and args[0] == "restore":
        with open(args[1]) as source:
            counts, chain = restore(json.load(source), args[2])
        print(json.dumps({"rows": counts, "chain": chain}))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
