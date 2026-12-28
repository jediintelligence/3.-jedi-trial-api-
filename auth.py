"""Members of the trial. Opening the app signs you in; there is nothing to type.

A new member can read but not record results: the address is public, so the
owner switches can_settle on by hand. The Android app sends its device id, so
reinstalling on the same phone comes back as the same member. Only hashes are
kept. (The key table is the old invite_code table.)
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import engine

LIFE_DAYS = 30                  # from the last use, not from joining
RENEW_AFTER = timedelta(days=1)  # at most one renewal write a day
UNAPPROVED_CAP = 500             # strangers cannot fill the table without end
UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _stamp(when):
    return when.strftime(UTC_FORMAT)


def _device_key(device):
    device = str(device or "")
    return _hash("device:" + device) if len(device) >= 16 and device.isalnum() else None


def any_member(conn):
    return conn.execute("SELECT 1 FROM members LIMIT 1").fetchone() is not None


def join(conn, device=None, now=None):
    """A token for this phone's member, or for a new read-only one."""
    now = now or datetime.now(timezone.utc)
    key = _device_key(device)
    token, expires = secrets.token_urlsafe(32), _stamp(now + timedelta(days=LIFE_DAYS))
    with conn:
        row = key and conn.execute("SELECT member_id FROM invite_code WHERE code_hash = ?", (key,)).fetchone()
        if row and row[0]:
            member_id = row[0]
            conn.execute("UPDATE members SET token_hash = ?, expires_at_utc = ? WHERE member_id = ?",
                         (_hash(token), expires, member_id))
        else:
            if conn.execute("SELECT COUNT(*) FROM members WHERE can_settle = 0").fetchone()[0] >= UNAPPROVED_CAP:
                raise ValueError("The trial is full")
            member_id = "M-" + secrets.token_hex(4)
            conn.execute("INSERT INTO members (member_id, token_hash, issued_at_utc, expires_at_utc, can_settle) "
                         "VALUES (?, ?, ?, ?, 0)", (member_id, _hash(token), _stamp(now), expires))
            if key:
                conn.execute("INSERT OR IGNORE INTO invite_code VALUES (?, ?, ?)", (key, member_id, _stamp(now)))
    return {"member_id": member_id, "token": token, "expires_at_utc": expires}


def bind(conn, member_id, device):
    """Remember which phone an existing member is on."""
    key = _device_key(device)
    if key:
        with conn:
            conn.execute("INSERT OR IGNORE INTO invite_code VALUES (?, ?, ?)",
                         (key, member_id, engine.now_utc()))


def find(conn, token, now=None):
    """The member holding this token, else None. Using it renews it."""
    now = now or datetime.now(timezone.utc)
    row = conn.execute("SELECT member_id, can_settle, expires_at_utc, owner FROM members WHERE token_hash = ?",
                       (_hash(token),)).fetchone()
    if not row or (not row[3] and row[2] <= _stamp(now)):  # the owner's phone never lapses
        return None
    expires, renewed = row[2], _stamp(now + timedelta(days=LIFE_DAYS))
    if expires < _stamp(now + timedelta(days=LIFE_DAYS) - RENEW_AFTER):
        with conn:
            conn.execute("UPDATE members SET expires_at_utc = ? WHERE member_id = ?", (renewed, row[0]))
        expires = renewed
    return {"member_id": row[0], "can_settle": bool(row[1]), "expires_at_utc": expires, "owner": bool(row[3])}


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
