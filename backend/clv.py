"""Closing price samples: one fetch two minutes out for the day's three top-ranked locks."""
from datetime import datetime, timedelta, timezone

import engine
import locker

from backend import ondemand, sports, store

A_DAY, WINDOW_SECONDS = 3, 150
FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def due(conn, now):
    """Of the three highest-ranked locks running today, those about to jump and not yet sampled."""
    local = now.astimezone(locker.PERTH)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    taken = conn.execute("SELECT COUNT(*) FROM fetch_log WHERE day_awst = ? AND kind = 'clv'",
                         (local.strftime("%Y-%m-%d"),)).fetchone()[0]
    if taken >= A_DAY:
        return []
    top = store.rows(conn, "SELECT t.ticket_id, t.market_id, t.selection, m.event_start_utc FROM trial_ticket t "
                           "JOIN market m ON m.market_id = t.market_id WHERE t.chain_seq IS NOT NULL AND "
                           "t.market_type <> 'FUTURES' AND m.event_start_utc > ? AND m.event_start_utc <= ? "
                           "ORDER BY COALESCE(t.confidence, 0) DESC, t.ticket_id LIMIT 3",
                     (start.strftime(FORMAT), (start + timedelta(days=1)).strftime(FORMAT)))
    soon = (now + timedelta(seconds=WINDOW_SECONDS)).strftime(FORMAT)
    done = {r[0] for r in conn.execute("SELECT ticket_id FROM clv_sample").fetchall()}
    return [t for t in top if now.strftime(FORMAT) < t["event_start_utc"] <= soon
            and t["ticket_id"] not in done][:A_DAY - taken]


def run(conn, api=None, now=None):
    """Sample what is due. A miss is retried next tick while the window is open."""
    now = now or datetime.now(timezone.utc)
    sampled = []
    for ticket in due(conn, now):
        used, budget, last_reset, credits, hard = conn.execute(
            "SELECT daily_cycles_used, daily_budget, last_reset_date_utc, credits_remaining, hard_stop "
            "FROM quote_governor WHERE id = 1").fetchone()
        if hard or credits <= 100 or (last_reset == engine.today_utc() and used >= budget):
            break
        try:
            prices, sides = ondemand._prices(api or ondemand.client(), ticket["market_id"], ticket["selection"])
        except Exception as exc:
            print(f"[clv] {ticket['ticket_id']} no price ({type(exc).__name__})", flush=True)
            continue
        stamp = now.strftime(FORMAT)
        with conn:
            ondemand._count(conn, now, "clv")
            conn.executemany(sports.HISTORY_SQL, [(ticket["market_id"], r, q[0], stamp, q[1], q[2])
                                                  for r, q in sides.items()])
            conn.execute("INSERT OR IGNORE INTO clv_sample (ticket_id, at_utc) VALUES (?,?)",
                         (ticket["ticket_id"], stamp))
        sampled.append(ticket["ticket_id"])
    return sampled
