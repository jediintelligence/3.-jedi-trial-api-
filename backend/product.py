"""Boards, search and the futures book."""
import hashlib
from datetime import datetime, timedelta, timezone

from flask import Blueprint, g, jsonify, request

import db
import engine
from operators import BUTTONS, OPERATORS

from backend import big5, boards, intel, markets, ondemand, racing_authorities, ready, shop_prices, track_record, sports, store, top20

product = Blueprint("product", __name__)
COMMISSION = next(o["commission"] for o in OPERATORS if o["name"] == "Betfair AU")
BOOK_STAKE = (2, 3)    # percent of the paper bank, per ticket
BOOK_CAP = 10          # percent open across all futures: the safer end of 10 to 15
OPEN_SQL = ("SELECT COALESCE(SUM(t.stake), 0) FROM trial_ticket t WHERE t.market_type = 'FUTURES' AND NOT EXISTS "
            "(SELECT 1 FROM trial_result r WHERE r.ticket_id = t.ticket_id AND r.superseded_by IS NULL "
            "AND r.outcome <> 'UNSETTLED')")
FRESH = timedelta(hours=24)


@product.errorhandler(ValueError)
def bad_input(exc):
    return jsonify(error=str(exc)), 400


@product.post("/paper/results")
def paper_results():
    """Whether the legs of paper bets kept on the phone have won. Reads only."""
    sent = request.get_json(silent=True) or {}
    legs = sent.get("legs")
    if not (isinstance(legs, list) and len(legs) <= 200 and all(
            isinstance(x, dict) and isinstance(x.get("runner"), str) and isinstance(x.get("after"), str)
            and isinstance(x.get("market_id", ""), str) for x in legs)):
        return jsonify(error="bad legs"), 400
    return jsonify(results=store.run(lambda conn: intel.leg_results(conn, legs)))


@product.get("/boards")
def board():
    horizon, hours = request.args.get("horizon", "today"), request.args.get("hours", type=int)
    return jsonify(ready.serve(("boards", horizon, hours), lambda: board_data(horizon, hours)))


def board_data(horizon="today", hours=None):
    now = datetime.now(timezone.utc)

    def query(conn):
        return {**boards.build(conn, horizon, now, COMMISSION, hours=hours), "rail": boards.counts(conn, now),
                "unmatched": sum(not c["allowed"] for c in sports.competitions(conn)),
                "price_limit": {"pulls": markets.PRICE_PULLS_A_DAY, "cap": markets.PRICE_PULL_CAP,
                                "used": ondemand.pulls_used(conn, now.astimezone(boards.PERTH).strftime("%Y-%m-%d")),
                                "markets": markets.PRICE_PULLS_A_DAY * markets.PRICE_PULL_CAP},
                "taps": {"used": conn.execute(
                    "SELECT COUNT(*) FROM fetch_log WHERE kind = 'ondemand' AND day_awst = ?",
                    (now.astimezone(boards.PERTH).strftime("%Y-%m-%d"),)).fetchone()[0], "limit": ondemand.PER_DAY},
                "commission": COMMISSION, "operators": BUTTONS}

    found = store.run(query)
    try:  # outside the database call: a slow price service must not hold a connection
        waiting = store.run(lambda conn: boards.unpriced(
            conn, horizon, now, {r["market_id"] for r in boards.entries(conn, horizon, now, COMMISSION)}))
        book = shop_prices.favourites(waiting, horizon)
        if book:
            found.update(store.run(lambda conn: boards.build(conn, horizon, now, COMMISSION, book, hours)))
    except Exception as exc:
        print(f"[shop] unpriced rows left as they are ({type(exc).__name__})", flush=True)
    try:
        found["shop_credit"] = shop_prices.attach(found, horizon)
    except Exception as exc:
        found["shop_credit"] = None
        print(f"[shop] board left without prices ({type(exc).__name__})", flush=True)
    # A row priced from the bookmakers shows their price even if nothing else matched.
    if not found["shop_credit"] and any(leg.get("source") == "book" for row in found["singles"] + found["multis"] + found["best"]
                                        for leg in row.get("legs", [row])):
        found["shop_credit"] = dict(shop_prices.CREDIT)
    return found


@product.get("/top20")
def top_twenty():
    sport = request.args.get("sport", "all")
    if sport not in top20.POOLS:
        return jsonify(error="unknown list"), 400
    return jsonify(ready.serve(("top20", sport), lambda: store.run(
        lambda conn: top20.top(conn, datetime.now(timezone.utc), COMMISSION, sport))))


def record_data():
    return store.run(track_record.build)


@product.get("/record")
def record():
    return jsonify(ready.serve(("record",), record_data))


@product.get("/big5")
def big_five():
    now = datetime.now(timezone.utc)
    return jsonify(store.run(lambda conn: big5.show(conn, now, COMMISSION)))


@product.get("/competitions")
def competitions():
    """Every name the feed has returned, ticked or unmatched."""
    return jsonify(competitions=store.run(sports.competitions),
                   owner=bool(g.member and g.member.get("owner")))


@product.post("/competitions")
def tick():
    if not (g.member and g.member.get("owner")):
        return jsonify(error="only the owner can do this"), 403
    if intel.paused():
        return jsonify(error=intel.PAUSED_WHY), 409
    data = request.get_json(silent=True) or {}
    sport, name, allow = data.get("sport"), data.get("name"), data.get("allowed")
    if not isinstance(allow, bool):
        raise ValueError("allowed must be true or false")
    changed = store.run(lambda c: c.execute("UPDATE competition SET allowed = ? WHERE sport = ? AND name = ?",
                                            (int(allow), str(sport), str(name))).rowcount)
    if not changed:
        raise ValueError("the feed has not returned that name")
    return jsonify(status="saved")


@product.get("/tracks")
def tracks():
    store.run(racing_authorities.place_known)
    return jsonify(unmatched=store.run(racing_authorities.unmatched),
                   owner=bool(g.member and g.member.get("owner")))


@product.post("/tracks")
def place_track():
    if not (g.member and g.member.get("owner")):
        return jsonify(error="only the owner can do this"), 403
    data = request.get_json(silent=True) or {}
    store.run(lambda c: racing_authorities.map_track(c, str(data.get("name")), data.get("state")))
    return jsonify(status="saved")


@product.post("/cards/<ticket_id>/lock")
def tap_lock(ticket_id):
    if not (g.member and g.member.get("owner")):
        return jsonify(error="only the owner can do this"), 403
    if intel.paused():
        return jsonify(error=intel.PAUSED_WHY), 409
    conn = db.connect()
    try:
        return jsonify(ondemand.lock(conn, ticket_id))
    finally:
        conn.close()


@product.get("/search")
def search():
    now = datetime.now(timezone.utc)
    return jsonify(results=store.run(lambda c: boards.search(c, request.args.get("q", ""), now)))


def _prices(conn, market_id):
    found = conn.execute("SELECT runner, price, fetched_at_utc FROM quote_history WHERE market_id = ? AND "
                         "fetched_at_utc = (SELECT MAX(fetched_at_utc) FROM quote_history WHERE market_id = ?)",
                         (market_id, market_id)).fetchall()
    return {r[0]: r[1] for r in found}, found[0][2] if found else None


@product.get("/futures")
def futures():
    def query(conn):
        listed, book = [], []
        for m in store.rows(conn, "SELECT market_id, sport, venue, market_name, scheduled_conclusion_utc "
                                  "FROM market WHERE market_type = 'FUTURES' ORDER BY sport, market_name"):
            prices, at = _prices(conn, m["market_id"])
            listed.append({**m, "priced_utc": at, "runners": [
                {"name": r, "price": p} for r, p in sorted(prices.items(), key=lambda kv: (kv[1], kv[0]))]})
        for t in store.rows(conn, "SELECT t.ticket_id, t.market_id, t.selection, t.stake, t.price_taken, "
                                  "t.lock_time_utc, m.sport, m.market_name, r.outcome FROM trial_ticket t "
                                  "JOIN market m ON m.market_id = t.market_id LEFT JOIN trial_result r ON "
                                  "r.ticket_id = t.ticket_id AND r.superseded_by IS NULL "
                                  "WHERE t.market_type = 'FUTURES' ORDER BY t.lock_time_utc DESC"):
            prices, at = _prices(conn, t["market_id"])
            now_price = prices.get(t["selection"])
            clv = None
            if now_price and t["price_taken"] and at > t["lock_time_utc"]:
                clv = round((t["price_taken"] / now_price - 1) * 100, 1)
            book.append({**t, "price_now": now_price, "clv": clv})
        return {"markets": listed, "book": book, "stake_range": BOOK_STAKE, "cap": BOOK_CAP,
                "exposure": conn.execute(OPEN_SQL).fetchone()[0],
                "owner": bool(g.member and g.member.get("owner"))}

    return jsonify(store.run(query))


@product.post("/futures/add")
def add_future():
    if not (g.member and g.member.get("owner")):
        return jsonify(error="only the owner can do this"), 403
    data = request.get_json(silent=True) or {}
    market_id, runner, stake = data.get("market_id"), data.get("runner"), data.get("stake")
    if isinstance(stake, bool) or not isinstance(stake, (int, float)) or not BOOK_STAKE[0] <= stake <= BOOK_STAKE[1]:
        raise ValueError(f"stake must be {BOOK_STAKE[0]} to {BOOK_STAKE[1]} percent")
    conn = db.connect()
    try:
        row = conn.execute("SELECT market_type FROM market WHERE market_id = ?", (str(market_id),)).fetchone()
        if not row or row[0] != "FUTURES":
            raise ValueError("not a futures market")
        prices, at = _prices(conn, str(market_id))
        price = prices.get(runner)
        seen = at and datetime.strptime(at, boards.FORMAT).replace(tzinfo=timezone.utc)
        if not price or datetime.now(timezone.utc) - seen > FRESH:
            raise ValueError("no price from the last day for that selection")
        ticket_id = f"FUT-{market_id}-{hashlib.sha256(runner.encode()).hexdigest()[:8]}"
        if conn.execute("SELECT 1 FROM trial_ticket WHERE ticket_id = ?", (ticket_id,)).fetchone():
            raise ValueError("already in the futures book")
        held = conn.execute(OPEN_SQL).fetchone()[0]
        if held + stake > BOOK_CAP:
            raise ValueError(f"futures are capped at {BOOK_CAP}% open: {held:g}% held, so {stake:g}% will not fit")
        with conn:
            conn.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, "
                         "stake) VALUES (?,?,'FUTURES','betfair_au',?,?)", (ticket_id, market_id, runner, stake))
        engine.lock_ticket(conn, ticket_id, price)
    finally:
        conn.close()
    return jsonify(ticket_id=ticket_id, price_taken=price)
