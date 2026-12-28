"""Members of the trial. A token is issued once, on first open, and never renewed.

Anyone who opens the app becomes a member and can read it. Recording a result,
or anything else that writes, needs can_settle, which the owner sets by hand in
the database: the address is public and the ledger cannot be edited afterwards.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

TRIAL_DAYS = 30
MEMBER_CAP = 100  # a stranger cannot fill the table
UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def any_member(conn):
    return conn.execute("SELECT 1 FROM members LIMIT 1").fetchone() is not None


def join(conn, now=None):
    """Issue one member token. Only its hash is kept."""
    now = now or datetime.now(timezone.utc)
    if conn.execute("SELECT COUNT(*) FROM members").fetchone()[0] >= MEMBER_CAP:
        raise ValueError("The trial is full")
    member_id, token = "M-" + secrets.token_hex(4), secrets.token_urlsafe(32)
    expires = (now + timedelta(days=TRIAL_DAYS)).strftime(UTC_FORMAT)
    with conn:
        conn.execute("INSERT INTO members (member_id, token_hash, issued_at_utc, expires_at_utc) "
                     "VALUES (?, ?, ?, ?)", (member_id, _hash(token), now.strftime(UTC_FORMAT), expires))
    return {"member_id": member_id, "token": token, "expires_at_utc": expires}


def find(conn, token, now=None):
    """The member holding this token while the trial lasts, else None."""
    now = now or datetime.now(timezone.utc)
    row = conn.execute("SELECT member_id, can_settle, expires_at_utc FROM members WHERE token_hash = ?",
                       (_hash(token),)).fetchone()
    if not row or row[2] <= now.strftime(UTC_FORMAT):
        return None
    return {"member_id": row[0], "can_settle": bool(row[1]), "expires_at_utc": row[2]}
