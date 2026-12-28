"""A lock tapped by hand: one fresh fetch of that one market, then the lock.

It does not wait for the 30-minute spacing, because the fetch is the freshness.
It still counts: six a day, and against the day's and month's totals.
"""
import json
import os
from datetime import datetime, timedelta, timezone

import engine
import fetcher
import hard_gates
import locker

from backend import market_only, markets, racing_authorities, sports, store

PER_DAY, ATTEMPTS = 6, 3
FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class NoPrice(ValueError):
    pass


def client():
    """The fetch loop's own login, so one refused password stops both."""
    import scheduler
    held = scheduler._scheduler
    if held.stopped:
        raise NoPrice("No price: the Betfair login was refused, so fetching is stopped.")
    if fetcher.missing_env():
        raise NoPrice("No price: the feed is not set up on this server.")
    held.client = held.client or fetcher.Betfair(*(os.environ[n] for n in fetcher.ENV))
    return held.client


def _ticket(conn, ticket_id, now):
    found = store.rows(conn, "SELECT t.ticket_id, t.market_id, t.selection, t.chain_seq, t.gates_failed, "
                             "t.gates_flags, t.selection_source, t.stub, m.event_start_utc FROM trial_ticket t "
                             "JOIN market m ON m.market_id = t.market_id WHERE t.ticket_id = ?", (ticket_id,))
    if not found:
        raise ValueError("no such card")
    t = found[0]
    if t["chain_seq"] is not None:
        raise ValueError("already locked")
    if not t["event_start_utc"] or t["event_start_utc"] <= now.strftime(FORMAT):
        raise ValueError("the event has started")
    if t["event_start_utc"] > (now + timedelta(minutes=markets.PRICE_WINDOW_MINUTES)).strftime(FORMAT):
        raise ValueError(f"this can be locked in the last {markets.PRICE_WINDOW_MINUTES} minutes before it starts")
    only = market_only.FLAG in (t["gates_flags"] or "")
    if t["stub"] or t["gates_failed"] != "" or not (only or t["selection_source"] == "FUSION"):
        raise ValueError("this pick did not pass its gates, so it cannot be locked")
    if conn.execute("SELECT 1 FROM agent_veto WHERE market_id = ? AND runner = ? AND agent = 'SKEPTIC'",
                    (t["market_id"], t["selection"])).fetchone():
        raise ValueError("the skeptic vetoed this pick")
    if not racing_authorities.lockable(conn, t["market_id"]):
        raise ValueError(racing_authorities.NO_BODY)
    return {**t, "market_only": only}


def _budget(conn, now):
    """A tap draws on the day's price pulls, inside the month's credits. Set cycles never count."""
    credits, hard = conn.execute("SELECT credits_remaining, hard_stop FROM quote_governor WHERE id = 1").fetchone()
    day = now.astimezone(locker.PERTH).strftime("%Y-%m-%d")
    tapped = conn.execute("SELECT COUNT(*) FROM fetch_log WHERE day_awst = ? AND kind = 'ondemand'",
                          (day,)).fetchone()[0]
    if tapped >= PER_DAY:
        raise NoPrice("No price: all six lock fetches for today are used.")
    if hard or credits <= 100:
        raise NoPrice("No price: this month's fetch limit is reached.")
    if pulls_used(conn, day) >= markets.PRICE_PULLS_A_DAY:
        raise NoPrice("No price: today's price pulls are used.")


def pulls_used(conn, day):
    """Price pulls spent on a Perth day, automatic and tapped."""
    return conn.execute("SELECT COUNT(*) FROM fetch_log WHERE day_awst = ? AND kind IN ('price','ondemand')",
                        (day,)).fetchone()[0]


def counter(conn, now):
    """One line: what each daily allowance has used, and why checks did not pull."""
    day = now.astimezone(locker.PERTH).strftime("%Y-%m-%d")
    kinds = dict(conn.execute("SELECT kind, COUNT(*) FROM fetch_log WHERE day_awst = ? GROUP BY kind",
                              (day,)).fetchall())
    used = kinds.get("price", 0) + kinds.get("ondemand", 0)
    failed = kinds.get("price_failed", 0)
    cycles, last_reset = conn.execute(
        "SELECT daily_cycles_used, last_reset_date_utc FROM quote_governor WHERE id = 1").fetchone()
    skipped = sorted((k[5:], n) for k, n in kinds.items() if k.startswith("skip:"))
    return (f"{day}: pulls {used} of {markets.PRICE_PULLS_A_DAY} ({used - failed} succeeded, {failed} failed), "
            f"cycles {cycles if last_reset == engine.today_utc() else 0} of {markets.CYCLES_A_DAY}, "
            f"CLV {kinds.get('clv', 0)} of 3; checks skipped {sum(n for _, n in skipped)}"
            + (" (" + ", ".join(f"{why} {n}" for why, n in skipped) + ")" if skipped else ""))


def _count(conn, now, kind="ondemand"):
    """One fetch spent from the month's credits and logged under its own kind. The
    cycle count and last_poll_epoch are the governor's, and are left alone."""
    conn.execute("UPDATE quote_governor SET credits_remaining = credits_remaining - 1 WHERE id = 1")
    locker.log_fetch(conn, kind, now)


def _prices(api, market_id, selection):
    """({runner: back}, {runner: (back, lay, matched)}) for the one market, or NoPrice."""
    catalogue = api.call("listMarketCatalogue", {
        "filter": {"marketIds": [market_id]}, "maxResults": 1,
        "marketProjection": ["RUNNER_DESCRIPTION"]})
    books = api.call("listMarketBook", {
        "marketIds": [market_id], "priceProjection": {"priceData": ["EX_BEST_OFFERS"]}})
    if not catalogue or not books or books[0].get("status") != "OPEN" or books[0].get("inplay"):
        raise NoPrice("closed")
    names = {r["selectionId"]: r["runnerName"] for r in catalogue[0].get("runners", [])}
    quotes = {sports.label(names[r["selectionId"]], r.get("handicap")): markets.quote(r)
              for r in books[0]["runners"] if r.get("status") == "ACTIVE" and r["selectionId"] in names}
    prices = {name: q[0] for name, q in quotes.items() if q}
    if selection not in prices:
        raise NoPrice("no price")
    judged = markets.even_line(prices) if any(n.rsplit(" ", 1)[-1][:1] in "+-" for n in prices) else prices
    if not markets.book_ok(judged.values()):
        raise NoPrice("the market's prices do not add up")
    return prices, {name: q for name, q in quotes.items() if q}


def lock(conn, ticket_id, api=None, now=None):
    """Fetch and lock. Three attempts, then NoPrice. Nothing is locked on a stored price."""
    now = now or datetime.now(timezone.utc)
    ticket = _ticket(conn, ticket_id, now)
    _budget(conn, now)
    api = api or client()
    prices = sides = None
    for attempt in range(1, ATTEMPTS + 1):
        try:
            prices, sides = _prices(api, ticket["market_id"], ticket["selection"])
            break
        except Exception as exc:
            reason = str(exc) if isinstance(exc, (fetcher.FetchError, NoPrice)) else type(exc).__name__
            print(f"[lock] {ticket_id} attempt {attempt}: no price ({reason})", flush=True)
            if "LOGIN_FAILED" in reason:  # repeating a refused password could lock the account
                import scheduler
                scheduler._scheduler.stopped = True
                break
    if not prices:
        raise NoPrice("No price. Nothing was locked.")
    stamp = now.strftime(FORMAT)
    price = prices[ticket["selection"]]
    with conn:
        _count(conn, now)
        conn.executemany(sports.HISTORY_SQL, [(ticket["market_id"], runner, q[0], stamp, q[1], q[2])
                                              for runner, q in sides.items()])
        conn.execute("INSERT OR REPLACE INTO quote VALUES (?, ?, ?)", (ticket_id, price, stamp))
    if ticket["market_only"]:  # the gates again, on the price just fetched
        failed = market_only.gates(prices, ticket["selection"], mids={
            name: markets.mid(q[0], q[1]) for name, q in sides.items()})["failed"]
        if failed:
            raise ValueError(f"the new price fails {', '.join(failed)}, so nothing was locked")
    done = engine.lock_ticket(conn, ticket_id, price)
    print(f"[lock] {ticket_id} quoted fresh at {price:.2f} and locked on a tap; {counter(conn, now)}", flush=True)
    return {**done, "price_taken": price}
