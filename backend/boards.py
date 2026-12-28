"""Three boards per horizon: singles, multis, and the best of both.

A row is MODEL only where a pick passed every gate. Everything else takes its
probability from the market and says MARKET-ONLY.
"""
from datetime import datetime, timedelta, timezone
from itertools import combinations

from backend import markets, store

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
    found = store.rows(conn, "SELECT q.market_id, q.runner, q.price, q.fetched_at_utc, m.sport, m.market_type, "
                             "m.venue, m.race_no, m.market_name, m.event_start_utc FROM quote_history q "
                             "JOIN market m ON m.market_id = q.market_id WHERE m.event_start_utc > ? "
                             "AND m.event_start_utc <= ? AND m.market_type <> 'FUTURES'", (start, end))
    out = {}
    for row in found:
        held = out.get(row["market_id"])
        if not held or row["fetched_at_utc"] > held[2]:
            held = out[row["market_id"]] = (row, {}, row["fetched_at_utc"])
        if row["fetched_at_utc"] == held[2]:
            held[1][row["runner"]] = row["price"]
    for row, prices, _ in out.values():  # ladders stored before lines were paired
        if row["market_type"] == "LINE":
            even = markets.even_line(prices)
            prices.clear()
            prices.update(even)
    return out


def entries(conn, horizon, now, commission):
    """One row per market: the gated pick, else the market's own favourite."""
    start, end = window(horizon, now)
    picks = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT t.market_id, t.selection, t.confidence FROM trial_ticket t JOIN market m ON m.market_id = "
        "t.market_id WHERE m.event_start_utc > ? AND m.event_start_utc <= ? AND t.selection_source = 'FUSION' "
        "AND COALESCE(t.gates_failed, '') = '' AND COALESCE(t.stub, 0) = 0", (start, end)).fetchall()}
    tickets = {(r[0], r[1]): r[2] for r in conn.execute(
        "SELECT t.market_id, t.selection, t.ticket_id FROM trial_ticket t JOIN market m ON m.market_id = "
        "t.market_id WHERE m.event_start_utc > ? AND m.event_start_utc <= ?", (start, end)).fetchall()}
    out = []
    for market_id, (row, prices, at) in latest_prices(conn, start, end).items():
        if len(prices) < 2:
            continue
        pick = picks.get(market_id)
        if pick and pick[0] in prices and pick[1]:
            runner, p, market_only = pick[0], pick[1], False
        else:
            runner = min(prices, key=lambda r: (prices[r], r))
            p, market_only = (1 / prices[runner]) / sum(1 / v for v in prices.values()), True
        price = prices[runner]
        where = f"{row['venue'] or ''}{' R' + str(row['race_no']) if row['race_no'] else ''}".strip()
        out.append({"market_id": market_id, "ticket_id": tickets.get((market_id, runner)), "sport": row["sport"], "sports": [row["sport"]],
                    "event": where, "market": row["market_name"], "market_type": row["market_type"],
                    "two_way": len(prices) == 2, "start_utc": row["event_start_utc"], "priced_utc": at,
                    "runner": runner, "p": p, "price": price, "ev": p * net(price, commission) - 1,
                    "market_only": market_only,
                    "price_ok": abs(markets.price_check(prices) - 1) <= markets.PRICE_TOLERANCE})
    return out


def price_report(conn, now):
    """{sport: (markets, failed, worst chance x price, where)} for the next week."""
    out = {}
    for row, prices, _ in latest_prices(conn, *(now.strftime(FORMAT), window("week", now)[1])).values():
        if len(prices) < 2:
            continue
        value = markets.price_check(prices)
        count, failed, worst, where = out.get(row["sport"], (0, 0, 1.0, ""))
        if abs(value - 1) > abs(worst - 1):
            worst, where = value, f"{row['venue']}{' R' + str(row['race_no']) if row['race_no'] else ''} {row['market_type']}"
        out[row["sport"]] = (count + 1, failed + (abs(value - 1) > markets.PRICE_TOLERANCE), worst, where)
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
    used, out = {}, []
    for row in rows:
        if any(used.get(s, 0) >= PER_SPORT for s in row["sports"]):
            continue
        for s in row["sports"]:
            used[s] = used.get(s, 0) + 1
        out.append(row)
        if len(out) == size:
            break
    return out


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
    return [row for row in ranked if row in out]


def build(conn, horizon, now, commission):
    if horizon not in HORIZONS:
        raise ValueError("horizon must be today, 48h or week")
    every = entries(conn, horizon, now, commission)
    singles = _capped(sorted(every, key=lambda r: (-r["p"], r["market_id"])))
    multis = []
    for legs in combinations(every, LEGS):  # all open picks, not board one
        if len({_race(leg) for leg in legs}) != LEGS or sum(leg["market_only"] for leg in legs) > 1:
            continue
        price, p = 1.0, 1.0
        for leg in legs:
            price, p = price * leg["price"], p * leg["p"]
        if price < MULTI_FLOOR:
            continue
        multis.append({"legs": list(legs), "sports": [leg["sport"] for leg in legs], "price": price, "p": p,
                       "ev": p * net(price, commission) - 1, "market_only": any(leg["market_only"] for leg in legs)})
    multis = sorted(multis, key=lambda r: (len(set(r["sports"])) < LEGS, -r["p"],  # different sports first
                                           r["legs"][0]["market_id"], r["legs"][1]["market_id"]))
    multis = _rotated(multis)
    pool = [{**e, "legs": [e]} for e in every] + [dict(m) for m in multis]  # not board one
    for row in pool:
        row["score"] = row["ev"] * row["p"] - LEG_COST * len(row["legs"])
    best = _best(pool)
    return {"horizon": horizon, "singles": singles, "multis": multis, "best": best}


def counts(conn, now):
    """Open markets per sport over the next week."""
    start, end = now.strftime(FORMAT), window("week", now)[1]
    found = dict(conn.execute(
        "SELECT sport, COUNT(*) FROM market m WHERE event_start_utc > ? AND event_start_utc <= ? AND "
        "market_type <> 'FUTURES' AND EXISTS (SELECT 1 FROM quote_history q WHERE q.market_id = m.market_id) "
        "GROUP BY sport", (start, end)).fetchall())
    return [{"id": s, "name": markets.NAMES[s], "markets": found.get(s, 0), "temporary": s in markets.TEMPORARY}
            for s in markets.RAIL]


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
