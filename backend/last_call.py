"""A last look at a locked pick before the start. The lock is never edited: a
pick the late news goes against is shown as pulled, beside the original record.
"""
from datetime import datetime, timedelta, timezone

import engine

from backend import dispatch, store

WINDOW = timedelta(minutes=15)


def pulled(conn, card):
    """Why a locked pick was pulled, or None. Only news that arrived before the start counts."""
    if not card.get("lock_time_utc") or not card.get("event_start_utc"):
        return None
    since, start = card["lock_time_utc"], card["event_start_utc"]
    key = (card["market_id"], card["selection"], since, start)
    if conn.execute("SELECT 1 FROM scratching WHERE market_id = ? AND runner = ? "
                    "AND detected_at_utc > ? AND detected_at_utc < ?", key).fetchone():
        return "Scratched after it locked."
    row = conn.execute("SELECT reason FROM agent_veto WHERE market_id = ? AND runner = ? "
                       "AND at_utc > ? AND at_utc < ?", key).fetchone()
    return row[0] if row else None


def run(conn, now=None):
    """Ask the skeptic once more about each locked pick close to its start.
    Only when outside AI may be sent data: the built-in rules have no case to make."""
    now = now or datetime.now(timezone.utc)
    if not dispatch.may_send():
        return []
    stamp = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    due = conn.execute(
        "SELECT ticket_id, market_id, selection FROM trial_ticket t WHERE chain_seq IS NOT NULL "
        "AND event_start_utc > ? AND event_start_utc <= ? "
        "AND NOT EXISTS (SELECT 1 FROM signal s WHERE s.cycle = 'LAST-' || t.ticket_id)",
        (stamp(now), stamp(now + WINDOW))).fetchall()
    conn.commit()
    out = []
    for ticket_id, market_id, runner in due:
        signal = dispatch.run_skeptic(market_id, "LAST-" + ticket_id, True, runner)
        if not signal or runner not in signal["body"]["veto"]:
            continue
        reason = f"Skeptic pulled it at the last call: {signal['body']['note'] or 'no reason given'}"
        conn.execute("INSERT INTO agent_veto (market_id, runner, agent, version, provider, call_id, reason, at_utc) "
                     "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (market_id, runner, agent) DO NOTHING",
                     (market_id, runner, "SKEPTIC", signal["version"], signal["provider"], signal["call_id"],
                      reason, engine.now_utc()))
        conn.commit()
        out.append(ticket_id)
    return out
