"""Three boards per horizon: singles, multis, and the best of both.

A row is MODEL only where a pick passed every gate. Everything else takes its
probability from the market and says MARKET-ONLY.
"""
import json
import math
import re
from datetime import datetime, timedelta, timezone
from itertools import combinations

from backend import afl, markets, store

FORMAT = "%Y-%m-%dT%H:%M:%SZ"
PERTH = timezone(timedelta(hours=8))
HORIZONS = ("today", "48h", "week")
SIZE, PER_SPORT, LEGS, MULTI_FLOOR, LEG_COST, LEG_REPEAT = 20, 3, 2, 2.00, 0.02, 3
ONLY_PER_SPORT, ONLY_TOTAL = 1, 4  # market-only rows on the best board


# Hours from now. The windows do not overlap, so no event sits on two horizons.
WINDOWS = {"today": (0, 24), "48h": (24, 48), "week": (48, 24 * 7)}


def window(horizon, now):
    return tuple((now + timedelta(hours=h)).strftime(FORMAT) for h in WINDOWS[horizon])


def net(price, commission):
    """The price after commission on the winnings."""
    return 1 + (price - 1) * (1 - commission)


def latest_prices(conn, start, end):
    """{market_id: (market row, {runner: price}, fetched at)} for events in the window."""
    found = store.rows(conn, "SELECT q.market_id, q.runner, q.price, q.lay, q.fetched_at_utc, m.sport, m.market_type, "
                             "m.venue, m.race_no, m.market_name, m.event_start_utc FROM quote_history q "
                             "JOIN display_market m ON m.market_id = q.market_id WHERE m.event_start_utc > ? "
                             "AND m.event_start_utc <= ? AND m.market_type <> 'FUTURES'", (start, end))
    out = {}
    for row in found:
        held = out.get(row["market_id"])
        if not held or row["fetched_at_utc"] > held[2]:
            held = out[row["market_id"]] = (row, {}, row["fetched_at_utc"])
        if row["fetched_at_utc"] == held[2]:
            held[1][row["runner"]] = row["price"]
            held[0].setdefault("mids", {})[row["runner"]] = markets.mid(row["price"], row["lay"])
    for row, prices, _ in out.values():  # ladders stored before lines were paired
        if row["market_type"] == "LINE":
            even = markets.even_line(prices)
            prices.clear()
            prices.update(even)
    return out


def entries(conn, horizon, now, commission, every=False):
    """One row per market: the gated pick, else the market's own favourite. With every, a pick
    turned down only for its price still gives its chance."""
    start, end = window(horizon, now)
    picks = {r[0]: (r[1], r[2], _basis(r[3], r[4]), r[5]) for r in conn.execute(
        "SELECT t.market_id, t.selection, t.confidence, t.gates_flags, t.agents, COALESCE(t.gates_failed, '') "
        "FROM trial_ticket t JOIN display_market m ON m.market_id = "
        "t.market_id WHERE m.event_start_utc > ? AND m.event_start_utc <= ? AND (t.selection_source = 'FUSION' "
        "OR t.gates_flags LIKE '%FORM%') AND COALESCE(t.stub, 0) = 0", (start, end)).fetchall()
        if r[5] == "" or (every and r[5] == "value")}
    tickets = {(r[0], r[1]): r[2] for r in conn.execute(
        "SELECT t.market_id, t.selection, t.ticket_id FROM trial_ticket t JOIN display_market m ON m.market_id = "
        "t.market_id WHERE m.event_start_utc > ? AND m.event_start_utc <= ?", (start, end)).fetchall()}
    out = []
    for market_id, (row, prices, at) in latest_prices(conn, start, end).items():
        if not markets.book_ok(prices.values()):
            continue
        mids = {r: row["mids"][r] for r in prices}
        pick = picks.get(market_id)
        forecast = afl.matched(conn, row["event_start_utc"], prices) if row["sport"] == "AFL" else None
        if forecast and max(forecast.values()) > .5:
            runner = max(forecast, key=forecast.get)
            p, market_only, basis = forecast[runner], False, "Team ratings"
        elif pick and pick[0] in prices and pick[1]:
            runner, p, market_only, basis = pick[0], pick[1], pick[3] != "", pick[2]
        else:
            runner = min(prices, key=lambda r: (prices[r], r))
            p, market_only = (1 / mids[runner]) / sum(1 / v for v in mids.values()), True
            basis = "Price only"
        price = prices[runner]
        where = f"{row['venue'] or ''}{' R' + str(row['race_no']) if row['race_no'] else ''}".strip()
        out.append({"market_id": market_id, "ticket_id": tickets.get((market_id, runner)), "sport": row["sport"], "sports": [row["sport"]],
                    "event": where, "market": row["market_name"], "market_type": row["market_type"],
                    "two_way": len(prices) == 2, "start_utc": row["event_start_utc"], "priced_utc": at,
                    "runner": runner, "p": p, "price": price, "ev": p * net(price, commission) - 1, "basis": basis,
                    "afl_model": bool(forecast and max(forecast.values()) > .5), "market_only": market_only, **_freshness(now, row["event_start_utc"], at)})
    return out


def _basis(flags, agents):
    """What a pick's chance rests on, in words."""
    if "FORM" in (flags or "").split(","):
        return "Price, box record and starts"
    used = {a.get("provider") for a in json.loads(agents or "[]") if a.get("agent") not in ("PRICE", "SKEPTIC")}
    return "Price, form and AI" if used - {"rules"} else "Price and form" if used else "Price only"


def _freshness(now, start, priced):
    """STALE is a price too old to act on. A row is actionable only with a fresh
    price and a start inside the pricing window."""
    stale = not priced or priced < (now - timedelta(minutes=markets.STALE_AFTER_MINUTES)).strftime(FORMAT)
    soon = start <= (now + timedelta(minutes=markets.PRICE_WINDOW_MINUTES)).strftime(FORMAT)
    return {"stale": stale, "soon": soon, "actionable": soon and not stale}


def unpriced(conn, horizon, now, held):
    """Catalogue markets in the window that have no price yet."""
    start, end = window(horizon, now)
    found = store.rows(conn, "SELECT market_id, sport, market_type, venue, race_no, market_name, event_start_utc "
                             "FROM display_market WHERE event_start_utc > ? AND event_start_utc <= ? AND "
                             "market_type <> 'FUTURES' ORDER BY event_start_utc, market_id", (start, end))
    out = []
    for row in found:
        if row["market_id"] in held:
            continue
        where = f"{row['venue'] or ''}{' R' + str(row['race_no']) if row['race_no'] else ''}".strip()
        out.append({"market_id": row["market_id"], "ticket_id": None, "sport": row["sport"],
                    "sports": [row["sport"]], "event": where, "market": row["market_name"],
                    "market_type": row["market_type"], "two_way": False, "start_utc": row["event_start_utc"],
                    "priced_utc": None, "runner": None, "p": None, "price": None, "ev": None,
                    "market_only": True, **_freshness(now, row["event_start_utc"], None)})
    return out


def from_bookmakers(open_rows, book, now):
    """Rows priced by the bookmakers because the exchange has no price yet. Always
    market-only, never actionable: there is no exchange price to log."""
    out = []
    for row in open_rows:
        prices = book.get(row["market_id"])
        if not prices:
            continue
        runner = min(prices, key=lambda r: (prices[r], r))
        price = prices[runner]
        p = (1 / price) / sum(1 / v for v in prices.values())
        out.append({**row, "two_way": len(prices) == 2, "runner": runner, "p": p, "price": price,
                    "ev": p * price - 1, "source": "book", "priced_utc": now.strftime(FORMAT),
                    "stale": False, "actionable": False})
    return out


def _rotated(multis):
    """The best twenty, with no leg in more than LEG_REPEAT of them."""
    used, out = {}, []
    for row in multis:
        ids = [leg["market_id"] for leg in row["legs"]]
        if len(out) < SIZE and all(used.get(i, 0) < LEG_REPEAT for i in ids):
            used.update({i: used.get(i, 0) + 1 for i in ids})
            out.append(row)
    return out


def _race(leg):
    """Two markets on one race or match are still one race."""
    return leg["sport"], leg["event"], leg["start_utc"]


def _capped(rows, size=SIZE):
    """A spread of sports first, then whatever is next until the board is full."""
    used, out, held = {}, [], []
    for row in rows:
        if any(used.get(s, 0) >= PER_SPORT for s in row["sports"]):
            held.append(row)
            continue
        for s in row["sports"]:
            used[s] = used.get(s, 0) + 1
        out.append(row)
    chosen = {id(r) for r in (out + held)[:size]}
    return [r for r in rows if id(r) in chosen]


def _best(pool):
    """Board three. Model rows outrank market-only ones whatever the price, then the
    market-only cap applies. Each sport with a model pick keeps at least one."""
    ranked = sorted(pool, key=lambda r: (r["market_only"], -r["score"], r["legs"][0]["market_id"], len(r["legs"])))
    used, short, out = {}, {}, []

    def take(row):
        bare = [leg["sport"] for leg in row["legs"] if leg["market_only"]]
        if len(out) == SIZE or any(used.get(s, 0) >= PER_SPORT for s in row["sports"]):
            return
        if bare and (sum(r["market_only"] for r in out) == ONLY_TOTAL or any(short.get(s, 0) >= ONLY_PER_SPORT for s in bare)):
            return
        for s in row["sports"]:
            used[s] = used.get(s, 0) + 1
        for s in bare:
            short[s] = short.get(s, 0) + 1
        out.append(row)

    first = {}
    for row in ranked:
        if not row["market_only"] and len(row["legs"]) == 1:
            first.setdefault(row["sports"][0], row)
    for row in first.values():  # the guarantee, before anything can crowd a sport out
        take(row)
    for row in ranked:
        if row not in out:
            take(row)
    # Short of twenty: fill with the next best, each still marked for what it is.
    for row in ranked:
        if len(out) < SIZE and row not in out:
            out.append(row)
    return [row for row in ranked if row in out]


def build(conn, horizon, now, commission, book=None, hours=None):
    if horizon not in HORIZONS:
        raise ValueError("horizon must be today, 48h or week")
    every = entries(conn, horizon, now, commission)
    # Board one lists the catalogue: what starts soonest first, so it can be priced,
    # then the rest by chance, then what has no price yet.
    waiting = unpriced(conn, horizon, now, {r["market_id"] for r in every})
    every = every + from_bookmakers(waiting, book or {}, now)
    held = {r["market_id"] for r in every}
    if hours:  # only events starting inside this many hours
        until = (now + timedelta(hours=hours)).strftime(FORMAT)
        every = [r for r in every if r["start_utc"] <= until]
        waiting = [r for r in waiting if r["start_utc"] <= until]
    listed = every + [r for r in waiting if r["market_id"] not in held]
    singles = _capped(sorted(listed, key=lambda r: (not r["soon"], r["p"] is None, -(r["p"] or 0),
                                                   r["start_utc"] if r["p"] is None else "", r["market_id"])))
    multis = []
    for legs in combinations(every, LEGS):  # all open picks, not board one
        if len({_race(leg) for leg in legs}) != LEGS:
            continue
        price, p = 1.0, 1.0
        for leg in legs:
            price, p = price * leg["price"], p * leg["p"]
        if price < MULTI_FLOOR:
            continue
        multis.append({"stale": any(leg["stale"] for leg in legs),
                       "actionable": all(leg["actionable"] for leg in legs), "legs": list(legs), "sports": [leg["sport"] for leg in legs], "price": price, "p": p,
                       "ev": p * net(price, commission) - 1, "market_only": any(leg["market_only"] for leg in legs)})
    multis = sorted(multis, key=lambda r: (sum(leg["market_only"] for leg in r["legs"]), len(set(r["sports"])) < LEGS, -r["p"],  # different sports first
                                           r["legs"][0]["market_id"], r["legs"][1]["market_id"]))
    multis = _rotated(multis)
    pool = [{**e, "legs": [e]} for e in every] + [dict(m) for m in multis]  # not board one
    for row in pool:
        row["score"] = row["ev"] * row["p"] - LEG_COST * len(row["legs"])
    best = _best(pool)
    return {"horizon": horizon, "singles": singles, "multis": multis, "best": best}


TOP_LEGS, TOP_MAX_LEGS, TOP_REPEAT, TOP_AGE_MINUTES = 24, 4, 5, 90
PAYS = (2, 5, 10)  # the least a multi on each list returns per dollar
BANDS = ((0, .3), (.3, .45), (.45, .6), (.6, 1.01))


def top(conn, now, commission):
    """The twenty likeliest singles, and the twenty likeliest multis at each payout,
    strictly by chance. Later days are used only when the next 24 hours are short."""
    oldest = (now - timedelta(minutes=TOP_AGE_MINUTES)).strftime(FORMAT)
    singles = []
    for horizon in HORIZONS:
        if len(singles) < SIZE:
            likeliest = {}  # one row an event, however many markets it has
            for row in singles + [r for r in entries(conn, horizon, now, commission, True) if (r["priced_utc"] or "") >= oldest]:
                held = likeliest.get(_race(row))
                if not held or row["p"] > held["p"]:
                    likeliest[_race(row)] = row
            singles = sorted(likeliest.values(), key=lambda r: (-r["p"], r["start_utc"], r["market_id"]))
    made = []
    for size in range(LEGS, TOP_MAX_LEGS + 1):
        for legs in combinations(singles[:TOP_LEGS], size):
            price = math.prod(leg["price"] for leg in legs)
            if price >= PAYS[0]:
                made.append((math.prod(leg["p"] for leg in legs), price, legs))
    made.sort(key=lambda m: (-m[0], -m[1], [leg["market_id"] for leg in m[2]]))

    def priced(row):  # the least that pays for the risk, after commission
        needs = 1 + (1 / row["p"] - 1) / (1 - commission)
        return {**row, "needs": math.ceil(needs * 100 - 1e-9) / 100, "fair": row["price"] >= needs}

    multis = {}
    for least in PAYS:
        used, chosen = {}, set()
        for most in (TOP_REPEAT, TOP_REPEAT * 2, SIZE):  # the same leg again only when the list is short
            for i, (_, price, legs) in enumerate(made):
                if len(chosen) == SIZE:
                    break
                if price < least or i in chosen or any(used.get(leg["market_id"], 0) >= most for leg in legs):
                    continue
                used.update({leg["market_id"]: used.get(leg["market_id"], 0) + 1 for leg in legs})
                chosen.add(i)
        out = [priced({"p": made[i][0], "price": made[i][1], "legs": list(made[i][2]),
                       "start_utc": min(leg["start_utc"] for leg in made[i][2])}) for i in sorted(chosen)]
        multis[str(least)] = out
    return {"singles": [priced(r) for r in singles[:SIZE]], "multis": multis, "proof": proof(conn), "commission": commission,
            "priced_utc": max((r["priced_utc"] for r in singles[:SIZE]), default=None)}


def proof(conn):
    """How often finished picks won against the chance given beforehand."""
    bare = lambda name: re.sub(r"^\s*\d+\.\s*", "", name or "")
    results = {(r[0], bare(r[1])): r[2] for r in conn.execute(
        "SELECT market_id, runner, status FROM race_result WHERE status IN ('WINNER', 'LOSER')").fetchall()}
    done = [(r[2], results[r[0], bare(r[1])] == "WINNER") for r in conn.execute(
        "SELECT market_id, selection, confidence FROM trial_ticket WHERE confidence IS NOT NULL").fetchall()
        if (r[0], bare(r[1])) in results]
    out = []
    for low, high in BANDS:
        group = [d for d in done if low <= d[0] < high]
        if group:
            out.append({"low": low, "high": min(high, 1), "picks": len(group), "said": sum(d[0] for d in group) / len(group),
                        "won": sum(d[1] for d in group) / len(group)})
    return out


def counts(conn, now):
    """Open markets per sport over the next week."""
    start, end = now.strftime(FORMAT), window("week", now)[1]
    found = dict(conn.execute(
        "SELECT sport, COUNT(*) FROM display_market m WHERE event_start_utc > ? AND event_start_utc <= ? AND "
        "market_type <> 'FUTURES' GROUP BY sport", (start, end)).fetchall())
    return [{"id": s, "name": markets.NAMES[s], "markets": found.get(s, 0), "temporary": s in markets.TEMPORARY}
            for s in markets.RAIL + (("WNBL",) if found.get("WNBL") else ())]


def search(conn, text, now):
    """Meetings, runners, markets and sports that contain the words."""
    wanted = text.strip().lower()
    if len(wanted) < 2 or len(wanted) > 60:
        raise ValueError("search for 2 to 60 characters")
    start, end = now.strftime(FORMAT), window("week", now)[1]
    out = []
    for market_id, (row, prices, at) in latest_prices(conn, start, end).items():
        fields = [row["venue"] or "", row["market_name"] or "", markets.NAMES.get(row["sport"], row["sport"])]
        runners = [r for r in prices if wanted in r.lower()]
        if runners or any(wanted in f.lower() for f in fields):
            out.append({"market_id": market_id, "sport": row["sport"], "event": row["venue"],
                        "race_no": row["race_no"], "market": row["market_name"],
                        "start_utc": row["event_start_utc"], "priced_utc": at,
                        "runners": [{"name": r, "price": prices[r]} for r in (runners or sorted(prices, key=prices.get))[:4]]})
    return sorted(out, key=lambda r: r["start_utc"])[:30]
