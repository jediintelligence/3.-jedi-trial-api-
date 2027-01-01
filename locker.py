"""Lock due tickets before the jump, then store the closing price.

Runs after every fetcher tick. It asks Betfair for nothing: every price here
came from a cycle the governor allowed. Locking is engine.lock_ticket, unchanged.
"""
from datetime import datetime, timedelta, timezone

import engine

from backend import intel, racing_authorities

# Cycles are at least 30 minutes apart, so a window longer than that leaves room
# for one more quote between the lock and the jump.
LOCK_LEAD_SECONDS = 35 * 60
MAX_QUOTE_AGE_SECONDS = 35 * 60  # an older price is not one that could be taken
DOG_SECONDS = 10 * 60  # greyhound prices settle late, and the rule was tested at the jump: lead and price age
# Twelve fetches a day: three at set Perth times, six tapped locks, three CLV samples.
SLOTS = ("09:00", "17:30")
SLOT_GRACE_SECONDS = 20 * 60
PERTH = timezone(timedelta(hours=8))
UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _stamp(when):
    return when.strftime(UTC_FORMAT)


def slot_start(now):
    """The set time this moment serves, as a UTC datetime, or None."""
    local = now.astimezone(PERTH)
    for slot in SLOTS:
        hour, minute = map(int, slot.split(":"))
        start = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if 0 <= (local - start).total_seconds() < SLOT_GRACE_SECONDS:
            return start.astimezone(timezone.utc)
    return None


def due_kind(conn, now=None):
    """'cycle' or None. The governor still has the last word."""
    now = now or datetime.now(timezone.utc)
    row = conn.execute("SELECT last_poll_epoch FROM quote_governor WHERE id = 1").fetchone()
    last = row[0] if row and row[0] else 0
    start = slot_start(now)
    return "cycle" if start and last < start.timestamp() else None


def paced(conn, now=None):
    """True when the loop should leave the daily budget alone for now."""
    return due_kind(conn, now) is None


def log_fetch(conn, kind, now=None):
    now = now or datetime.now(timezone.utc)
    conn.execute("INSERT OR IGNORE INTO fetch_log (at_epoch, day_awst, kind) VALUES (?,?,?)",
                 (now.timestamp(), now.astimezone(PERTH).strftime("%Y-%m-%d"), kind))
    conn.commit()


def lock_due(conn, now=None):
    """Lock every ticket that passed its gates and jumps within the lead. Return their ids."""
    now = now or datetime.now(timezone.utc)
    if intel.paused():
        return []
    due = conn.execute(
        "SELECT t.ticket_id, q.fused_price, q.fetched_at_utc, m.event_start_utc, m.sport "
        "FROM trial_ticket t JOIN market m ON m.market_id = t.market_id "
        "JOIN quote q ON q.ticket_id = t.ticket_id "
        "WHERE t.chain_seq IS NULL AND (t.selection_source = 'FUSION' OR t.gates_flags LIKE ?) "
        "AND t.gates_failed = '' "
        "AND COALESCE(t.stub, 0) = 0 AND m.event_start_utc > ? AND m.event_start_utc <= ? "
        "AND NOT EXISTS (SELECT 1 FROM agent_veto v WHERE v.market_id = t.market_id AND v.runner = t.selection "
        "AND v.agent = 'SKEPTIC')",
        ("MARKET_ONLY%", _stamp(now), _stamp(now + timedelta(seconds=LOCK_LEAD_SECONDS)))).fetchall()
    conn.commit()
    locked = []
    for ticket_id, price, fetched, start, sport in due:
        age = now - datetime.strptime(fetched, UTC_FORMAT).replace(tzinfo=timezone.utc)
        if sport == "GRY" and (age.total_seconds() > DOG_SECONDS or start > _stamp(now + timedelta(seconds=DOG_SECONDS))):
            continue  # looked at again next minute
        if age.total_seconds() > MAX_QUOTE_AGE_SECONDS:
            print(f"[lock] {ticket_id} not locked: quote is {int(age.total_seconds() // 60)} min old", flush=True)
            continue
        market_id = conn.execute("SELECT market_id FROM trial_ticket WHERE ticket_id = ?", (ticket_id,)).fetchone()[0]
        if not racing_authorities.lockable(conn, market_id):
            conn.commit()
            print(f"[lock] {ticket_id} not locked: {racing_authorities.NO_BODY}", flush=True)
            continue
        conn.commit()
        try:
            engine.lock_ticket(conn, ticket_id, price)
        except ValueError as exc:
            print(f"[lock] {ticket_id} not locked: {exc}", flush=True)
            continue
        lead = datetime.strptime(start, UTC_FORMAT).replace(tzinfo=timezone.utc) - now
        from backend import ondemand  # it imports this module
        print(f"[lock] {ticket_id} locked at {price:.2f} on a quote {int(age.total_seconds() // 60)} min old, "
              f"{int(lead.total_seconds() // 60)} min before jump; {ondemand.counter(conn, now)}", flush=True)
        conn.commit()
        locked.append(ticket_id)
    return locked


def close_due(conn, now=None):
    """After the jump, store the last quote before it on the locked row.

    Only a quote newer than the lock counts: the lock's own price would read as
    a CLV of zero that was never measured. Without one the column stays empty.
    """
    now = now or datetime.now(timezone.utc)
    due = conn.execute(
        "SELECT ticket_id, market_id, selection, lock_time_utc, event_start_utc FROM trial_ticket "
        "WHERE chain_seq IS NOT NULL AND closing_price IS NULL AND event_start_utc <= ?",
        (_stamp(now),)).fetchall()
    closed = []
    for ticket_id, market_id, runner, lock_time, start in due:
        row = conn.execute(
            "SELECT price FROM quote_history WHERE market_id = ? AND runner = ? "
            "AND fetched_at_utc > ? AND fetched_at_utc < ? ORDER BY fetched_at_utc DESC LIMIT 1",
            (market_id, runner, lock_time, start)).fetchone()
        if row:
            conn.execute("UPDATE trial_ticket SET closing_price = ? WHERE ticket_id = ?", (row[0], ticket_id))
            closed.append(ticket_id)
    conn.commit()
    return closed


def run(conn, now=None):
    locked = lock_due(conn, now)
    try:  # a snapshot that fails never undoes or delays a lock
        from backend import evidence
        evidence.capture(conn, now)
    except Exception as exc:
        print(f"[evidence] FAILED ({type(exc).__name__})", flush=True)
    try:
        from backend import form_model
        form_model.run(conn, now or datetime.now(timezone.utc))
    except Exception as exc:
        print(f"[history] FAILED ({type(exc).__name__})", flush=True)
    try:
        from backend import last_call
        last_call.run(conn, now)
    except Exception as exc:
        print(f"[last call] FAILED ({type(exc).__name__})", flush=True)
    return locked, close_due(conn, now)
