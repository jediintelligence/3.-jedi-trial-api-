"""The five best big multis over the next 48 hours, searched again every few minutes from
the prices already stored. Code, not an AI: it asks no provider and fetches nothing. It
also keeps watch on whether the rest of the system is doing its job."""
import heapq
import json
import math
import time
from datetime import datetime, timedelta, timezone
from itertools import combinations

import db
import engine

from backend import boards, store, top20

KEY = "TOP-BIG5"  # one row, rewritten by each search
PAYS = (10, 15, 25)  # the least each list pays per dollar
POOLS = ("", "racing:")  # everything, and the races on their own
SPACE = 500  # megabytes on the free database; past it nothing more can be saved
SHOWN, KEPT, EVERY = 5, 10, 290
# A leg over $4 is left out: in our finished races the longer prices lost the most.
LEG_PRICE, LEGS, DEEP_LEGS, PER_EVENT = (1.3, 4.0), 36, 20, 2
AGES = (timedelta(minutes=90), timedelta(hours=12))  # older prices only when fresh ones are short
NEAR = 3.0  # dollars back per $100 that count as level, so the better backed multi goes first
_searched = [0.0]
_said = {}


def _legs(conn, now, commission, age, racing=False):
    """The best-valued runners, at most two an event. Settled markets only, except on the racing
    list: races settle in their last minutes, so it takes the middle price of a loose one."""
    oldest, events = (now - age).strftime(boards.FORMAT), {}
    for horizon in ("today", "48h"):
        for row in boards.entries(conn, horizon, now, commission, True):
            if (row["sport"] not in top20.RACES if racing else not row["tight"]) or (row["priced_utc"] or "") < oldest:
                continue
            for name, (p, price) in row["field"].items():
                if LEG_PRICE[0] <= price <= LEG_PRICE[1]:
                    events.setdefault(boards._race(row), {})[row["market_id"], name] = {
                        **row, "runner": name, "p": p, "price": price,
                        "basis": row["basis"] if name == row["runner"] else "Price only"}
    value = lambda leg: (-leg["p"] * leg["price"], leg["market_id"], leg["runner"])
    legs = [leg for held in events.values() for leg in sorted(held.values(), key=value)[:PER_EVENT]]
    legs = sorted(legs, key=value)[:LEGS]
    backing = top20._backing(conn, [leg["market_id"] for leg in legs])
    return [top20._starred(leg, backing, commission) for leg in legs]


def _backed(leg):
    """The form or an AI picks this runner too."""
    return bool(leg["why"][2][1] or leg["why"][3][1])


def find(legs, commission):
    """({least: multis, best first}, how many combinations were looked at)."""
    count = 0
    numbers = [(leg["p"], leg["price"], boards._race(leg), _backed(leg)) for leg in legs]
    found = {least: [] for least in PAYS}
    for size in (2, 3, 4, 5):
        for some in combinations(range(len(legs) if size < 5 else min(len(legs), DEEP_LEGS)), size):
            count += 1
            price = math.prod(numbers[i][1] for i in some)
            if price < PAYS[0] or len({numbers[i][2] for i in some}) < size:
                continue
            p = math.prod(numbers[i][0] for i in some)
            back = 100 * p * boards.net(price, commission)
            rank = (round(back / NEAR), sum(numbers[i][3] for i in some) / size, p, some)
            for least in PAYS:
                if price >= least:
                    found[least].append((rank, price))
    out = {}
    for least, made in found.items():
        made = heapq.nlargest(4000, made)
        chosen, used = [], {}
        for most in (2, 3, KEPT):  # five that stand on different events, before five on the same one
            for entry in made:
                events = [numbers[i][2] for i in entry[0][3]]
                if len(chosen) == KEPT or entry in chosen or any(used.get(e, 0) >= most for e in events):
                    continue
                used.update({e: used.get(e, 0) + 1 for e in events})
                chosen.append(entry)
        out[str(least)] = []
        for (_, _, p, some), price in chosen:
            picked = sorted((legs[i] for i in some), key=lambda leg: leg["start_utc"])
            out[str(least)].append({**top20._multi(p, price, picked, commission), "backed": sum(map(_backed, picked)),
                                    "priced_utc": min(leg["priced_utc"] for leg in picked)})
    return out, count


def _read(conn, key):
    row = conn.execute("SELECT note FROM coach_note WHERE ticket_id = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else {}


def _write(conn, key, note):
    conn.execute("INSERT OR IGNORE INTO coach_note (ticket_id, sport, gate, note, structural, created_at_utc, cost) "
                 "VALUES (?,'ALL','none recorded','{}',0,?,0)", (key, engine.now_utc()))
    conn.execute("UPDATE coach_note SET note = ? WHERE ticket_id = ?", (json.dumps(note), key))


def _name(multi):
    return "|".join(sorted(f"{leg['market_id']}:{leg['runner']}" for leg in multi["legs"]))


def search(now=None):
    """One pass. Keeps the lists, and once a day files them to be scored."""
    from backend.product import COMMISSION
    if now is None and _searched[0] and time.monotonic() - _searched[0] < EVERY:
        return
    _searched[0] = time.monotonic()
    now = now or datetime.now(timezone.utc)
    day = now.astimezone(boards.PERTH).strftime("%Y-%m-%d")

    def work(conn):
        lists, count = {}, 0
        for prefix in POOLS:
            for age in AGES:
                found, looked = find(_legs(conn, now, COMMISSION, age, bool(prefix)), COMMISSION)
                count += looked
                if len(found[str(PAYS[0])]) >= SHOWN:
                    break
            lists.update({prefix + least: listed for least, listed in found.items()})
        before = _read(conn, KEY)
        known, stamp = before.get("known", {}), now.strftime(boards.FORMAT)
        names = {_name(m) for listed in lists.values() for m in listed}
        known = {name: known.get(name, stamp) for name in names}
        for listed in lists.values():
            for m in listed:
                m["found_utc"] = known[_name(m)]
        same = before.get("day") == day
        _write(conn, KEY, {"at_utc": stamp, "day": day, "runs": before.get("runs", 0) + 1 if same else 1,
                           "looked": (before.get("looked", 0) if same else 0) + count, "count": count, "lists": lists, "known": known})
        if now.astimezone(boards.PERTH).hour >= top20.MULTIS_FROM:
            filed = _read(conn, "TOP-" + day)
            new = {name: listed for name, listed in lists.items() if listed and name not in filed.get("big", {})}
            if new:
                filed = {"singles": {}, "multis": {}, **filed, "big": {**filed.get("big", {}), **{
                    least: [[round(m["p"], 4), round(m["price"], 2), [[leg["market_id"], leg["runner"]] for leg in m["legs"]]]
                            for m in listed[:SHOWN]] for least, listed in new.items()}}}
                _write(conn, "TOP-" + day, filed)
        return checks(conn, now)
    for check in store.run(work):
        if _said.get(check["name"]) != check["ok"]:
            _said[check["name"]] = check["ok"]
            print(f"[watch] {check['name']}: {'ok' if check['ok'] else 'NEEDS A LOOK'}, {check['said']}", flush=True)


def checks(conn, now):
    """Is each part doing its job? Plain counts from what was stored."""
    ago = lambda **gap: (now - timedelta(**gap)).strftime(boards.FORMAT)
    one = lambda sql, args=(): conn.execute(sql, args).fetchone()[0]
    out = []

    def add(name, ok, said):
        out.append({"name": name, "ok": bool(ok), "said": said})

    def minutes(stamp):
        return int((now - datetime.strptime(stamp, boards.FORMAT).replace(tzinfo=timezone.utc)).total_seconds() // 60) if stamp else None
    age = minutes(one("SELECT MAX(fetched_at_utc) FROM quote_history"))
    add("Prices coming in", age is not None and age <= 60, "none yet" if age is None else f"last one {age} min ago")
    age = minutes(_read(conn, KEY).get("at_utc"))
    add("Big multi search", age is not None and age <= 15, "starting up" if age is None else f"last search {age} min ago")
    where = ("FROM market m WHERE m.sport IN ('TB','HRN','GRY') AND m.market_type = 'MATCH' AND m.event_start_utc > ? AND m.event_start_utc < ? "
             "AND EXISTS (SELECT 1 FROM quote_history q WHERE q.market_id = m.market_id)")
    span = (ago(hours=27), ago(hours=3))
    ran = one("SELECT COUNT(*) " + where, span)
    done = one("SELECT COUNT(*) " + where + " AND EXISTS (SELECT 1 FROM race_result r WHERE r.market_id = m.market_id)", span)
    add("Race results", done >= ran * .7, f"{done} of {ran} finished races marked")
    since = now.timestamp() - 24 * 3600
    tried = one("SELECT COUNT(*) FROM agent_call WHERE at_epoch > ?", (since,))
    good = one("SELECT COUNT(*) FROM agent_call WHERE at_epoch > ? AND status = 'OK'", (since,))
    add("AI answers", good >= tried * .6, f"{good} of {tried} usable in the last day")
    waiting = one("SELECT COUNT(*) FROM track WHERE state IS NULL")
    add("Race tracks", not waiting, "all matched" if not waiting else f"{waiting} not matched to a state")
    if db.backend() == "postgres":
        used = one("SELECT pg_database_size(current_database())") // 2 ** 20
        add("Database space", used < SPACE * .8, f"{used} of {SPACE} MB used")
    return out


def show(conn, now, commission):
    """The lists as last searched, without anything that has started since."""
    held, stamp = _read(conn, KEY), now.strftime(boards.FORMAT)
    # The five are chosen to stand on different events, then put in order among themselves.
    order = lambda m: (-round(m["back"] / NEAR), -m["backed"] / len(m["legs"]), -m["p"])
    lists = {name: sorted([m for m in held.get("lists", {}).get(name, []) if m["start_utc"] > stamp][:SHOWN], key=order)
             for name in (prefix + str(least) for prefix in POOLS for least in PAYS)}
    return {"lists": lists, "commission": commission, "checks": checks(conn, now),
            "score": [s for s in top20.score(conn) if s["kind"] == "big"],
            **{k: held.get(k) for k in ("at_utc", "runs", "looked", "count")}}
