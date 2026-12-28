"""Lock due tickets before the jump, then store the closing price.

Runs after every fetcher tick. It asks Betfair for nothing: every price here
came from a cycle the governor allowed. Locking is engine.lock_ticket, unchanged.
"""
from datetime import datetime, timedelta, timezone

import engine

# Cycles are at least 30 minutes apart, so a window longer than that leaves room
# for one more quote between the lock and the jump.
LOCK_LEAD_SECONDS = 35 * 60
MAX_QUOTE_AGE_SECONDS = 35 * 60  # an older price is not one that could be taken
# Twelve fetches a day: nine at set Perth times, three two minutes before a jump.
SLOTS = ("09:00", "10:00", "11:00", "12:30", "14:00", "15:30", "17:00", "18:30", "20:00")
SLOT_GRACE_SECONDS = 20 * 60
TARGETED_A_DAY = 3
TARGET_SECONDS = 150             # how close to the jump a targeted fetch fires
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


def targeted_due(conn, now):
    """A locked pick is about to jump with no closing price, and one of the three is left."""
    day = now.astimezone(PERTH).strftime("%Y-%m-%d")
    used = conn.execute("SELECT COUNT(*) FROM fetch_log WHERE day_awst = ? AND kind = 'targeted'", (day,)).fetchone()[0]
    if used >= TARGETED_A_DAY:
        return False
    return conn.execute(
        "SELECT 1 FROM trial_ticket t JOIN market m ON m.market_id = t.market_id WHERE t.chain_seq IS NOT NULL "
        "AND t.closing_price IS NULL AND m.event_start_utc > ? AND m.event_start_utc <= ?",
        (_stamp(now), _stamp(now + timedelta(seconds=TARGET_SECONDS)))).fetchone() is not None


def due_kind(conn, now=None):
    """'cycle', 'targeted' or None. The governor still has the last word."""
    now = now or datetime.now(timezone.utc)
    row = conn.execute("SELECT last_poll_epoch FROM quote_governor WHERE id = 1").fetchone()
    last = row[0] if row and row[0] else 0
    start = slot_start(now)
    if start and last < start.timestamp():
        return "cycle"
    return "targeted" if targeted_due(conn, now) else None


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
    due = conn.execute(
        "SELECT t.ticket_id, q.fused_price, q.fetched_at_utc, m.event_start_utc "
        "FROM trial_ticket t JOIN market m ON m.market_id = t.market_id "
        "JOIN quote q ON q.ticket_id = t.ticket_id "
        "WHERE t.chain_seq IS NULL AND t.selection_source = 'FUSION' AND t.gates_failed = '' "
        "AND COALESCE(t.stub, 0) = 0 AND m.event_start_utc > ? AND m.event_start_utc <= ? "
        "AND NOT EXISTS (SELECT 1 FROM agent_veto v WHERE v.market_id = t.market_id AND v.runner = t.selection "
        "AND v.agent = 'SKEPTIC')",
        (_stamp(now), _stamp(now + timedelta(seconds=LOCK_LEAD_SECONDS)))).fetchall()
    conn.commit()
    locked = []
    for ticket_id, price, fetched, start in due:
        age = now - datetime.strptime(fetched, UTC_FORMAT).replace(tzinfo=timezone.utc)
        if age.total_seconds() > MAX_QUOTE_AGE_SECONDS:
            print(f"[lock] {ticket_id} not locked: quote is {int(age.total_seconds() // 60)} min old", flush=True)
            continue
        try:
            engine.lock_ticket(conn, ticket_id, price)
        except ValueError as exc:
            print(f"[lock] {ticket_id} not locked: {exc}", flush=True)
            continue
        lead = datetime.strptime(start, UTC_FORMAT).replace(tzinfo=timezone.utc) - now
        print(f"[lock] {ticket_id} locked at {price:.2f}, {int(lead.total_seconds() // 60)} min before jump", flush=True)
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
    return lock_due(conn, now), close_due(conn, now)
