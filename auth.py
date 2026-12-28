"""Members of the trial, signed in with an invite code the owner makes.

A code is bound to the first member it creates: entering it again, on a new or
cleared browser, reattaches to that member. So one code is one person, and a
second browser never becomes a second person. Only hashes are kept.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import engine

LIFE_DAYS = 30                  # from the last use, not from joining
RENEW_AFTER = timedelta(days=1)  # at most one renewal write a day
UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _stamp(when):
    return when.strftime(UTC_FORMAT)


def clean(code):
    """A code as typed: spaces, dashes and case do not matter."""
    return "".join(ch for ch in str(code or "") if ch.isalnum()).upper()


def any_member(conn):
    return conn.execute("SELECT 1 FROM members LIMIT 1").fetchone() is not None


def join(conn, code, now=None):
    """Sign in with an invite code. A new token replaces the member's old one."""
    now = now or datetime.now(timezone.utc)
    code_hash = _hash(clean(code))
    token, expires = secrets.token_urlsafe(32), _stamp(now + timedelta(days=LIFE_DAYS))
    with conn:
        # The write comes first so two uses of one new code cannot make two members.
        conn.execute("UPDATE invite_code SET created_at_utc = created_at_utc WHERE code_hash = ?", (code_hash,))
        row = conn.execute("SELECT member_id FROM invite_code WHERE code_hash = ?", (code_hash,)).fetchone()
        if not row:
            raise ValueError("That invite code is not recognised")
        member_id = row[0]
        if member_id:
            conn.execute("UPDATE members SET token_hash = ?, expires_at_utc = ? WHERE member_id = ?",
                         (_hash(token), expires, member_id))
        else:
            member_id = "M-" + secrets.token_hex(4)
            conn.execute("INSERT INTO members (member_id, token_hash, issued_at_utc, expires_at_utc, can_settle) "
                         "VALUES (?, ?, ?, ?, 1)", (member_id, _hash(token), _stamp(now), expires))
            conn.execute("UPDATE invite_code SET member_id = ? WHERE code_hash = ?", (member_id, code_hash))
    return {"member_id": member_id, "token": token, "expires_at_utc": expires}


def find(conn, token, now=None):
    """The member holding this token, else None. Using it renews it."""
    now = now or datetime.now(timezone.utc)
    row = conn.execute("SELECT member_id, can_settle, expires_at_utc FROM members WHERE token_hash = ?",
                       (_hash(token),)).fetchone()
    if not row or row[2] <= _stamp(now):
        return None
    expires, renewed = row[2], _stamp(now + timedelta(days=LIFE_DAYS))
    if expires < _stamp(now + timedelta(days=LIFE_DAYS) - RENEW_AFTER):
        with conn:
            conn.execute("UPDATE members SET expires_at_utc = ? WHERE member_id = ?", (renewed, row[0]))
        expires = renewed
    return {"member_id": row[0], "can_settle": bool(row[1]), "expires_at_utc": expires}


def second_member_exists(conn, member_id, now=None):
    now = now or datetime.now(timezone.utc)
    return conn.execute("SELECT 1 FROM members WHERE can_settle = 1 AND member_id <> ? AND expires_at_utc > ?",
                        (member_id, _stamp(now))).fetchone() is not None


def self_confirm(conn, result_id, member_id):
    """The marked fallback for a lone operator. engine.py and its two-person rule
    are untouched: the result stays UNCONFIRMED there, so a second member can still
    confirm it properly later, and it does not move the trial out of PENDING."""
    if second_member_exists(conn, member_id):
        raise ValueError("a second approved member exists: they must confirm this")
    with conn:
        row = conn.execute("SELECT entered_by, confirm_status, superseded_by, settlement_hash, outcome "
                           "FROM trial_result WHERE result_id = ?", (result_id,)).fetchone()
        if not row or row[0] != member_id:
            raise ValueError("self-confirm is only for a result you entered")
        if row[1] == "CONFIRMED" or row[2] is not None or row[4] == "UNSETTLED":
            raise ValueError("this result cannot be confirmed")
        if conn.execute("SELECT 1 FROM self_confirm WHERE result_id = ?", (result_id,)).fetchone():
            raise ValueError("already self-confirmed")
        at = engine.now_utc()
        digest = engine.sha256(f"{row[3]}|{member_id}|{at}")
        conn.execute("INSERT INTO self_confirm VALUES (?, ?, ?, ?)", (result_id, member_id, at, digest))
    return {"result_id": result_id, "confirm_status": "SELF-CONFIRMED", "confirm_hash": digest}
