"""The ranked lists: singles, multis and long shots, each strictly by chance, with stars
for the evidence behind a pick, and a running score of how the lists go."""
import json
import math
import re
import time
from datetime import datetime, timedelta, timezone
from itertools import combinations

import engine

from backend import boards, markets, store

RACES = ("TB", "HRN", "GRY")
POOLS = {"all": None, "racing": RACES, **{s: (s,) for s in RACES}}
SIZE, LEGS, MAX_LEGS, LEG_REPEAT, AGE_MINUTES = 20, 20, 4, 5, 90
PAYS = (2, 3, 4, 5, 10, 20)  # the least a multi on each list returns per dollar
LONG = ((5, 10), (10, 20), (20, 101))  # price bands for one long shot
BANDS = ((0, .3), (.3, .45), (.45, .6), (.6, 1.01))
LEG_KEYS = ("market_id", "sport", "event", "runner", "p", "price", "start_utc", "basis", "stars", "priced_utc")
RECORD_EVERY, RECORD_BEFORE, MULTIS_FROM, KEPT_DAYS = 300, timedelta(minutes=30), 12, 60
_recorded = [0.0]
_bare = lambda name: re.sub(r"^\s*\d+\.\s*", "", name or "")


def _backing(conn, ids):
    """{market_id: (runners the form picks, runners an AI picks)}."""
    out = {i: (set(), set()) for i in ids}
    ids = list(out)
    for at in range(0, len(ids), 200):
        part = ids[at:at + 200]
        marks = ",".join("?" * len(part))
        for market_id, body in conn.execute(
                f"SELECT market_id, body FROM agent_read WHERE agent IN ('TB_FORM','HRN_FORM','GRY_FORM') AND market_id IN ({marks})", part).fetchall():
            body = json.loads(body)
            for held, key in zip(out[market_id], ("probabilities", "ai")):
                if body.get(key):
                    held.add(_bare(max(body[key], key=body[key].get)))
        for market_id, runner in conn.execute(
                f"SELECT market_id, runner FROM history_pick WHERE market_id IN ({marks})", part).fetchall():
            out[market_id][0].add(_bare(runner))
    return out


def _priced(row, commission):
    """Adds the least price that pays for the risk after commission, and what $100 would bring back."""
    needs = 1 + (1 / row["p"] - 1) / (1 - commission)
    return {**row, "needs": math.ceil(needs * 100 - 1e-9) / 100, "fair": row["price"] >= needs,
            "back": round(100 * row["p"] * boards.net(row["price"], commission), 2)}


def _starred(row, backing, commission):
    """One star for each thing that stands behind the pick. Five is rare on purpose."""
    row = _priced(row, commission)
    form, ai = backing.get(row["market_id"], (set(), set()))
    name = _bare(row["runner"])
    why = [["Price checked in the last half hour", not row["stale"]], ["Market has settled", row["tight"]],
           ["Form or ratings pick it", name in form or row["basis"] in ("Price, box record and starts", "Team ratings")],
           ["An AI picked it too", name in ai], ["The price is fair", row["fair"]]]
    return {**{k: v for k, v in row.items() if k != "field"}, "why": why, "stars": sum(ok for _, ok in why)}


def _pool(conn, now, commission, sport):
    """Every event's likeliest pick, then its outsiders. Later days only when the next 24 hours are short."""
    oldest = (now - timedelta(minutes=AGE_MINUTES)).strftime(boards.FORMAT)
    wanted, likeliest = POOLS[sport], {}
    for horizon in boards.HORIZONS:
        if len(likeliest) >= SIZE:
            break
        for row in boards.entries(conn, horizon, now, commission, True):
            if (row["priced_utc"] or "") < oldest or wanted and row["sport"] not in wanted:
                continue
            held = likeliest.get(boards._race(row))  # one row an event, however many markets it has
            if not held or row["p"] > held["p"]:
                likeliest[boards._race(row)] = row
    backing = _backing(conn, [r["market_id"] for r in likeliest.values()])
    order = lambda r: (-r["p"], r["start_utc"], r["market_id"], r["runner"])
    singles = sorted((_starred(r, backing, commission) for r in likeliest.values()), key=order)
    outsiders = sorted((_starred({**r, "runner": name, "p": p, "price": price, "basis": "Price only", "ticket_id": None}, backing, commission)
                        for r in likeliest.values() for name, (p, price) in r["field"].items()
                        if name != r["runner"] and price >= LONG[0][0]), key=order)
    return singles, outsiders


def _legs(singles, least):
    """The likeliest legs that can reach the payout: four short favourites never pay $20."""
    if least >= 5:
        singles = [r for r in singles if r["price"] >= least ** (1 / MAX_LEGS)]
    legs = singles[:LEGS]
    if any(r["sport"] not in RACES for r in legs):  # half the places go to the races, when there are some
        races = [r for r in singles if r["sport"] in RACES][:LEGS // 2]
        legs = [r for r in singles if r not in races][:LEGS - len(races)] + races
    return legs


def _made(legs, least):
    made = []
    for size in range(2, MAX_LEGS + 1):
        for some in combinations(legs, size):
            price = math.prod(leg["price"] for leg in some)
            if price >= least:
                made.append((math.prod(leg["p"] for leg in some), price, some))
    return sorted(made, key=lambda m: (-m[0], -m[1], [leg["market_id"] for leg in m[2]]))


def _multis(singles, commission):
    out, short = {}, None
    for least in PAYS:
        if least >= 5:
            made = _made(_legs(singles, least), least)
        else:
            made = short = short or _made(_legs(singles, PAYS[0]), PAYS[0])
        used, chosen = {}, set()
        for most in (LEG_REPEAT, LEG_REPEAT * 2, SIZE):  # the same leg again only when the list is short
            for i, (_, price, some) in enumerate(made):
                if len(chosen) == SIZE:
                    break
                if price < least or i in chosen or any(used.get(leg["market_id"], 0) >= most for leg in some):
                    continue
                used.update({leg["market_id"]: used.get(leg["market_id"], 0) + 1 for leg in some})
                chosen.add(i)
        out[str(least)] = [_multi(*made[i], commission) for i in sorted(chosen)]
    return out


def _multi(p, price, legs, commission):
    """A multi is only as good as its weakest leg, so a star needs every leg to have earned it."""
    row = _priced({"p": p, "price": price, "legs": [{k: leg[k] for k in LEG_KEYS} for leg in legs],
                   "start_utc": min(leg["start_utc"] for leg in legs)}, commission)
    why = [[legs[0]["why"][i][0], all(leg["why"][i][1] for leg in legs)] for i in range(4)] + [["The price is fair", row["fair"]]]
    return {**row, "why": why, "stars": sum(ok for _, ok in why)}


def favourite(rows):
    """The one with the most behind it; the likelier of two with the same."""
    return max(rows, key=lambda r: (r["stars"], r["p"]), default=None)


def top(conn, now, commission, sport="all"):
    singles, outsiders = _pool(conn, now, commission, sport)
    multis = _multis(singles, commission)
    shown = singles[:SIZE]
    return {"sport": sport, "singles": shown, "multis": multis,
            "long": {str(low): [r for r in outsiders if low <= r["price"] < high][:SIZE] for low, high in LONG},
            "favourite": favourite(shown), "proof": proof(conn), "score": score(conn), "commission": commission,
            "priced_utc": max((r["priced_utc"] for r in shown), default=None)}


def record(now=None):
    """Keep what the lists said before each start, so they can be scored. A pick is
    updated until its event starts and never after. Multis are taken once a day."""
    from backend.product import COMMISSION
    if now is None and time.monotonic() - _recorded[0] < RECORD_EVERY and _recorded[0]:
        return
    _recorded[0] = time.monotonic()
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(boards.PERTH)
    key = "TOP-" + local.strftime("%Y-%m-%d")

    def work(conn):
        found = conn.execute("SELECT note FROM coach_note WHERE ticket_id = ?", (key,)).fetchone()
        held = json.loads(found[0]) if found else {"singles": {}, "multis": {}}
        before = json.dumps(held)
        singles, _ = _pool(conn, now, COMMISSION, "all")
        races, _ = _pool(conn, now, COMMISSION, "racing")
        until = (now + RECORD_BEFORE).strftime(boards.FORMAT)
        for r in singles + races:
            if r["start_utc"] <= until:
                held["singles"][r["market_id"]] = [r["runner"], r["stars"], round(r["p"], 4), r["price"]]
        if not held["multis"] and local.hour >= MULTIS_FROM:
            for name, rows in (("all", singles), ("racing", races)):
                for least, listed in _multis(rows, COMMISSION).items():
                    if listed:
                        held["multis"][f"{name}:{least}"] = [[round(m["p"], 4), round(m["price"], 2), [[leg["market_id"], leg["runner"]] for leg in m["legs"]]] for m in listed]
        if json.dumps(held) == before:
            return
        conn.execute("INSERT OR IGNORE INTO coach_note (ticket_id, sport, gate, note, structural, created_at_utc, cost) "
                     "VALUES (?,'ALL','none recorded','{}',0,?,0)", (key, engine.now_utc()))
        conn.execute("UPDATE coach_note SET note = ? WHERE ticket_id = ?", (json.dumps(held), key))
    store.run(work)


def _results(conn):
    return {(r[0], _bare(r[1])): r[2] for r in conn.execute("SELECT market_id, runner, status FROM race_result").fetchall()}


def score(conn):
    """How the kept picks went, at $2 each after commission: by stars, and by multi list."""
    from backend.product import COMMISSION
    notes = [json.loads(r[0]) for r in conn.execute(
        "SELECT note FROM coach_note WHERE ticket_id LIKE 'TOP-%' ORDER BY ticket_id DESC LIMIT ?", (KEPT_DAYS,)).fetchall()]
    results = _results(conn) if notes else {}
    groups = {}

    def add(key, said, price, statuses):
        if "LOSER" in statuses:
            won = 0
        elif statuses and all(s == "WINNER" for s in statuses):
            won = 1
        else:
            return  # still to run, or a leg was scratched
        group = groups.setdefault(key, [0, 0, 0.0, 0.0])
        group[0] += 1
        group[1] += won
        group[2] += said
        group[3] += 2 * (won * boards.net(price, COMMISSION) - 1)
    for note in notes:
        for market_id, (runner, stars, p, price) in note.get("singles", {}).items():
            add(("stars", str(stars)), p, price, [results.get((market_id, _bare(runner)))])
        for name, listed in note.get("multis", {}).items():
            for p, price, legs in listed:
                add(("multis", name), p, price, [results.get((m, _bare(r))) for m, r in legs])
        for name, listed in note.get("big", {}).items():
            for p, price, legs in listed:
                add(("big", name), p, price, [results.get((m, _bare(r))) for m, r in legs])
    return [{"kind": kind, "name": name, "bets": n, "won": won, "expected": round(said, 1), "net_dollars": round(net, 2)}
            for (kind, name), (n, won, said, net) in sorted(groups.items())]


def proof(conn):
    """How often finished picks won against the chance given beforehand."""
    results = {(r[0], _bare(r[1])): r[2] for r in conn.execute(
        "SELECT market_id, runner, status FROM race_result WHERE status IN ('WINNER', 'LOSER')").fetchall()}
    done = [(r[2], results[r[0], _bare(r[1])] == "WINNER") for r in conn.execute(
        "SELECT market_id, selection, confidence FROM trial_ticket WHERE confidence IS NOT NULL").fetchall()
        if (r[0], _bare(r[1])) in results]
    out = []
    for low, high in BANDS:
        group = [d for d in done if low <= d[0] < high]
        if group:
            out.append({"low": low, "high": min(high, 1), "picks": len(group), "said": sum(d[0] for d in group) / len(group),
                        "won": sum(d[1] for d in group) / len(group)})
    return out
