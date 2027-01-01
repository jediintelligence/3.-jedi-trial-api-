"""What happened and what was known: winners, lock snapshots, scores and the verdict.
Nothing here changes a ticket, a lock or a settlement."""
import json
import math
from datetime import datetime, timedelta, timezone

import engine
import fusion

from backend import markets, store

FORMAT = "%Y-%m-%dT%H:%M:%SZ"
PERTH = timezone(timedelta(hours=8))
RESULT_CALLS_A_DAY, RESULT_BATCH = 3, 100  # without prices Betfair allows 100 markets a request
RESULT_WAIT = timedelta(minutes=20)  # after the start, before asking who won
MATCH_WAIT, CRICKET_WAIT = timedelta(hours=3), timedelta(hours=5)  # a match still being played holds up the races
RESULT_KEPT = timedelta(days=85)     # Betfair holds runner status for 90
RESULT_PATIENCE = timedelta(hours=36)  # past this, newer races are asked about first
# One round of the owner's side-by-side paper tests: the same stake, two groups of picks, the
# first SIZE locked in each. While it runs, results are asked for hourly.
ROUND_START, ROUND_HOURS = datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc), 24 * 14
ROUND_SIZE, ROUND_STAKE, ROUND_CALLS = 100, 2.0, 30  # calls: the most extra result requests in a day
ROUND_TESTS = (("E", "Greyhounds, top dog at a fair price", lambda p, sport: sport == "GRY"),
               ("F", "Gallops and harness, $2.00 to $2.99", lambda p, sport: 2 <= p < 3 and sport in ("TB", "HRN")))
SETTLED = ("WINNER", "LOSER", "REMOVED", "PLACED")
LATE_SECONDS = 120   # a record taken longer after the lock than this says so
TRACKS = (("market", "Market only"), ("sport", "Sporting only"), ("blend", "Blend in use"), ("ai", "AI reads"),
          ("recent", "Trial: recent runs count more"), ("shrunk", "Trial: short records pulled to average"))
HALF_RUNS, PRIOR_RUNS, MIDFIELD = 2, 3, 5.5


def _stamp(when):
    return when.strftime(FORMAT)


def keep_ids(conn, market_id, names):
    """{selection id: runner name}, so a settled market can be read back by name."""
    conn.executemany("INSERT OR IGNORE INTO runner_id (market_id, selection_id, runner) VALUES (?,?,?)",
                     [(market_id, int(i), name) for i, name in names.items()])


def load(conn, market_ids):
    """Everything stored about these markets, in five requests to the database."""
    ids = list(dict.fromkeys(market_ids))
    data = {i: {"quotes": [], "signals": [], "runners": [], "names": {}} for i in ids}
    for start in range(0, len(ids), 500):
        part = ids[start:start + 500]
        marks = "(" + ",".join("?" * len(part)) + ")"
        for market_id, runner, back, lay, at in conn.execute(
                "SELECT market_id, runner, price, lay, fetched_at_utc FROM quote_history WHERE market_id IN "
                + marks + " ORDER BY fetched_at_utc", part).fetchall():
            data[market_id]["quotes"].append((runner, back, lay, at))
        for market_id, feature, runner, value, at in conn.execute(
                "SELECT market_id, feature, runner, value, at_utc FROM signal WHERE market_id IN "
                + marks + " ORDER BY at_utc", part).fetchall():
            data[market_id]["signals"].append((feature, runner, value, at))
        for market_id, selection_id, stored in conn.execute(
                "SELECT market_id, selection_id, form_record FROM runner WHERE market_id IN " + marks, part).fetchall():
            data[market_id]["runners"].append((selection_id, stored))
        for market_id, selection_id, runner in conn.execute(
                "SELECT market_id, selection_id, runner FROM runner_id WHERE market_id IN " + marks, part).fetchall():
            data[market_id]["names"][selection_id] = runner
        for market_id, stored in conn.execute(
                "SELECT market_id, runners FROM field_snapshot WHERE market_id IN " + marks + " ORDER BY at_utc",
                part).fetchall():
            data[market_id]["names"].update({int(i): name for i, name in json.loads(stored).items()})
    return data


def _names(conn, market_id):
    return load(conn, [market_id])[market_id]["names"]


LOCKED = "EXISTS (SELECT 1 FROM trial_ticket t WHERE t.market_id = m.market_id AND t.chain_seq IS NOT NULL)"


def due(conn, now):
    """Priced markets that have started and have no result yet: locked ones first, and
    inside each group the longest waiting. One still unanswered after a day and a half
    goes behind the rest, so it cannot hold up a place for ever."""
    return [r[0] for r in conn.execute(
        "SELECT m.market_id FROM market m WHERE m.market_type = 'MATCH' AND m.event_start_utc < "
        "CASE WHEN m.sport IN ('TB','HRN','GRY') THEN ? WHEN m.sport = 'CRICKET' THEN ? ELSE ? END "
        "AND m.event_start_utc > ? "
        "AND EXISTS (SELECT 1 FROM quote_history q WHERE q.market_id = m.market_id) "
        "AND NOT EXISTS (SELECT 1 FROM race_result r WHERE r.market_id = m.market_id) "
        "ORDER BY CASE WHEN " + LOCKED + " THEN 0 ELSE 1 END, "
        "CASE WHEN m.event_start_utc < ? THEN 1 ELSE 0 END, m.event_start_utc, m.market_id LIMIT ?",
        (_stamp(now - RESULT_WAIT), _stamp(now - CRICKET_WAIT), _stamp(now - MATCH_WAIT), _stamp(now - RESULT_KEPT), _stamp(now - RESULT_PATIENCE), RESULT_BATCH)).fetchall()]


def _ask(conn, client, ids, now, day):
    """One counted request. Returns the books and how many winners were stored."""
    with conn:
        conn.execute("INSERT INTO fetch_log (at_epoch, day_awst, kind) VALUES (?,?,'results')", (now.timestamp(), day))
    books = client.call("listMarketBook", {"marketIds": ids})
    written = 0
    held = load(conn, [b["marketId"] for b in books if b.get("status") == "CLOSED"])  # all at once: one by one took half a minute
    conn.commit()
    with conn:
        for book in books:
            if book.get("status") != "CLOSED":
                continue
            names = held[book["marketId"]]["names"]
            found = [(book["marketId"], names[r["selectionId"]], r["status"], _stamp(now))
                     for r in book.get("runners", [])
                     if r.get("selectionId") in names and r.get("status") in SETTLED]
            won = any(f[2] == "WINNER" for f in found)
            # Closed with every runner removed: the race was called off. Kept, so it is not asked about again.
            off = bool(found) and all(r.get("status") == "REMOVED" for r in book["runners"])
            if won or off:
                conn.executemany("INSERT OR IGNORE INTO race_result (market_id, runner, status, recorded_at_utc) "
                                 "VALUES (?,?,?,?)", found)
                written += won
    return books, written


def record_results(conn, client, now=None):
    """Ask the exchange who won, within its own small daily count. It is the
    exchange's word, not an official result: locks are still settled by hand."""
    now = now or datetime.now(timezone.utc)
    day = now.astimezone(PERTH).strftime("%Y-%m-%d")
    used = conn.execute("SELECT COUNT(*) FROM fetch_log WHERE day_awst = ? AND kind = 'results'", (day,)).fetchone()[0]
    last = conn.execute("SELECT MAX(at_epoch) FROM fetch_log WHERE kind = 'results'").fetchone()[0]
    ids = due(conn, now)
    conn.commit()
    limit, gap = RESULT_CALLS_A_DAY, 4 * 3600
    # A few minutes past the end, so the last hourly check is not missed.
    if ROUND_START <= now <= ROUND_START + timedelta(hours=ROUND_HOURS, minutes=10):
        before = conn.execute("SELECT COUNT(*) FROM fetch_log WHERE day_awst = ? AND kind = 'results' AND at_epoch < ?",
                              (day, ROUND_START.timestamp())).fetchone()[0]
        limit, gap = before + ROUND_CALLS, 3600
    if not ids or used >= limit or (last and now.timestamp() - last < gap):
        return 0
    books, written = _ask(conn, client, ids, now, day)
    # Asked for open and closed markets together, Betfair answers with the open ones, and
    # sometimes one just closed, and leaves the rest out without saying so. Ask once more
    # for what was left out, still inside the day's count.
    answered = {b["marketId"] for b in books}
    rest = [i for i in ids if i not in answered]
    if books and rest and used + 1 < limit:
        written += _ask(conn, client, rest, now + timedelta(seconds=1), day)[1]  # each request is logged at its own time
    print(f"[results] asked for {len(ids)} markets, {written} had a winner", flush=True)
    return written


def log_gates(conn, market_id, runner, failed, flags, stamp, conditions=None):
    conn.execute("INSERT OR IGNORE INTO gate_log (market_id, at_utc, runner, failed, flags, conditions) "
                 "VALUES (?,?,?,?,?,?)", (market_id, stamp, runner, failed, flags,
                                          json.dumps(conditions, default=str) if conditions else None))


def _prices(held, before):
    """{runner: (back, lay)} from the last quote taken before the start."""
    return {runner: (back, lay) for runner, back, lay, at in held["quotes"] if at < before}


def _agents(held, before, kind):
    """{agent: {runner: probability}} as last published before the start."""
    out = {}
    for feature, runner, value, at in held["signals"]:
        agent, _, what = feature.partition(".")
        if what == kind and at < before:
            out.setdefault(agent, {})[runner] = value
    return out


def _last_prices(conn, market_id, before):
    return _prices(load(conn, [market_id])[market_id], before)


def _reads(conn, market_id, before, kind):
    return _agents(load(conn, [market_id])[market_id], before, kind)


def capture(conn, now=None):
    """Save what was known when each pick locked. Written once, for picks not yet started.

    Prices, reads and conditions stamped after the lock are left out. The racecard
    has no history, so a record taken well after the lock is marked late."""
    now = now or datetime.now(timezone.utc)
    found = store.rows(conn, "SELECT t.ticket_id, t.market_id, t.selection, t.price_taken, t.lock_time_utc, "
                             "t.confidence, t.floor_price, t.gates_failed, t.gates_flags, t.agents, "
                             "m.event_start_utc FROM trial_ticket t JOIN market m ON m.market_id = t.market_id "
                             "WHERE t.chain_seq IS NOT NULL AND m.event_start_utc > ? AND NOT EXISTS "
                             "(SELECT 1 FROM lock_evidence e WHERE e.ticket_id = t.ticket_id)", (_stamp(now),))
    for t in found:
        market_id = t["market_id"]
        locked = datetime.strptime(t["lock_time_utc"], FORMAT).replace(tzinfo=timezone.utc)
        # "before" is exclusive, and a quote from the lock's own second counts.
        before = min(_stamp(locked + timedelta(seconds=1)), t["event_start_utc"])
        gate = conn.execute("SELECT conditions FROM gate_log WHERE market_id = ? AND conditions IS NOT NULL "
                            "AND at_utc <= ? ORDER BY at_utc DESC LIMIT 1",
                            (market_id, t["lock_time_utc"])).fetchone()
        body = {"ticket": t,
                "racecard": store.rows(conn, "SELECT * FROM runner WHERE market_id = ?", (market_id,)),
                "prices": _last_prices(conn, market_id, before),
                "reads": _reads(conn, market_id, before, "win_prob"),
                "conditions": json.loads(gate[0]) if gate else None,
                "late": (now - locked).total_seconds() > LATE_SECONDS}
        conn.execute("INSERT OR IGNORE INTO lock_evidence (ticket_id, taken_at_utc, body) VALUES (?,?,?)",
                     (t["ticket_id"], _stamp(now), json.dumps(body, default=str)))
    conn.commit()
    return len(found)


def trial_form(held, names_priced):
    """{track: {runner: p}} from the racecard's finishing places, two untested ways."""
    ids = held["names"]
    runs = {}
    for selection_id, stored in held["runners"]:
        record = json.loads(stored) if stored else None
        places = [r["place"] for r in record["runs"] if r["place"]] if record else []
        if ids.get(selection_id) in names_priced and places:
            runs[ids[selection_id]] = places
    if len(runs) < len(names_priced) or not runs:
        return {}
    out = {}
    for key in ("recent", "shrunk"):
        score = {}
        for runner, places in runs.items():
            if key == "recent":  # newest last: each step back counts for less
                weights = [0.5 ** (age / HALF_RUNS) for age in range(len(places) - 1, -1, -1)]
                score[runner] = sum(w * p for w, p in zip(weights, places)) / sum(weights)
            else:
                score[runner] = (sum(places) + PRIOR_RUNS * MIDFIELD) / (len(places) + PRIOR_RUNS)
        mean = sum(score.values()) / len(score)
        sd = math.sqrt(sum((v - mean) ** 2 for v in score.values()) / len(score))
        if sd:
            raw = {r: math.exp(-0.25 * (v - mean) / sd) for r, v in score.items()}
            out[key] = {r: v / sum(raw.values()) for r, v in raw.items()}
    return out


def tracks_from(held, start):
    """{track: {runner: probability}} for one race, from what was stored before it."""
    prices = _prices(held, start)
    if len(prices) < 2:
        return {}
    q, _ = fusion.devig({r: markets.mid(back, lay) for r, (back, lay) in prices.items()})
    if not q:
        return {}
    out = {"market": q, **trial_form(held, set(q))}
    for name, kind in (("sport", "win_prob"), ("ai", "ai_prob")):
        read = _agents(held, start, kind)
        read = {a: r for a, r in read.items() if a.endswith(("_FORM", "_STRUCTURE")) or a == "WEATHER"}
        full = fusion.normalised(read, q)
        if full:
            out[name] = fusion.pool(full, None, 0.0)
            if name == "sport":
                out["blend"] = fusion.pool(full, q, fusion.BETA)
    return out


def tracks(conn, market_id, start):
    return tracks_from(load(conn, [market_id])[market_id], start)


def brier(probabilities, winner):
    """Over the whole field: squared miss of every runner."""
    return sum((p - (runner == winner)) ** 2 for runner, p in probabilities.items())


def winner_of(conn, market_id):
    found = conn.execute("SELECT runner FROM race_result WHERE market_id = ? AND status = 'WINNER'",
                         (market_id,)).fetchall()
    return found[0][0] if len(found) == 1 else None  # a dead heat is left out


def resulted(conn):
    """[(market, sport, start, winners, removed)] for every market with a result."""
    races = {}
    for market_id, sport, start, runner, status in conn.execute(
            "SELECT m.market_id, m.sport, m.event_start_utc, r.runner, r.status FROM display_market m "
            "JOIN race_result r ON r.market_id = m.market_id").fetchall():
        race = races.setdefault(market_id, (sport, start, [], set()))
        if status == "WINNER":
            race[2].append(runner)
        elif status == "REMOVED":
            race[3].add(runner)
    return [(i, *race) for i, race in races.items()]


def without(probabilities, removed):
    """The same read with scratched runners taken out and the rest rescaled."""
    left = {r: p for r, p in probabilities.items() if r not in removed}
    total = sum(left.values())
    return {r: p / total for r, p in left.items()} if total else {}


def score(probabilities, winners):
    """(log loss, Brier, share of the top pick). A dead heat splits the win evenly."""
    share = {r: 1 / len(winners) for r in winners}
    top = max(probabilities, key=probabilities.get)
    return (sum(-math.log(max(probabilities.get(r, 0.0), 1e-6)) * share[r] for r in winners),
            sum((p - share.get(r, 0)) ** 2 for r, p in probabilities.items()),
            share.get(top, 0))


def round_tests(conn, states):
    """The two side-by-side tests: what each has bet, won and made after commission."""
    end = ROUND_START + timedelta(hours=ROUND_HOURS)
    rows = store.rows(conn, "SELECT t.ticket_id, t.price_taken, t.stake, m.sport, (SELECT o.commission_rate FROM "
                            "operator_registry o WHERE o.operator_id = t.operator_id) AS rate FROM trial_ticket t "
                            "JOIN market m ON m.market_id = t.market_id WHERE t.chain_seq IS NOT NULL AND t.market_type = 'MATCH' AND t.stake = ? "
                            "AND t.lock_time_utc >= ? AND t.lock_time_utc < ? ORDER BY t.chain_seq",
                      (ROUND_STAKE, _stamp(ROUND_START), _stamp(end)))
    out = []
    for key, name, fits in ROUND_TESTS:
        picks = [r for r in rows if r["price_taken"] and fits(r["price_taken"], r["sport"])][:ROUND_SIZE]
        won = [r for r in picks if states.get(r["ticket_id"]) == "WINNER"]
        lost = [r for r in picks if states.get(r["ticket_id"]) == "LOSER"]
        cash = (sum(r["stake"] * (r["price_taken"] - 1) * (1 - float(r["rate"] or 0)) for r in won)
                - sum(r["stake"] for r in lost))
        out.append({"test": key, "name": name, "bets": len(picks), "of": ROUND_SIZE, "won": len(won),
                    "lost": len(lost), "waiting": sum(r["ticket_id"] not in states for r in picks),
                    "net_dollars": round(cash, 2)})
    return {"stake": ROUND_STAKE, "ends_utc": _stamp(end), "tests": out}


def record(conn):
    """The paper locks against the exchange's results, one unit each before commission,
    and in dollars at the stake each was locked with, after it."""
    rows = store.rows(conn, "SELECT t.ticket_id, t.market_id, t.selection, t.price_taken, t.stake, m.event_start_utc, "
                            "(SELECT o.commission_rate FROM operator_registry o WHERE o.operator_id = t.operator_id) AS rate, "
                            "(SELECT COUNT(*) FROM lock_evidence e WHERE e.ticket_id = t.ticket_id) AS saved "
                            "FROM trial_ticket t JOIN market m ON m.market_id = t.market_id "
                            "WHERE t.chain_seq IS NOT NULL ORDER BY m.event_start_utc, t.ticket_id")
    races = {r[0]: r for r in resulted(conn)}
    states, net, cash, staked, run, worst, count = {}, 0.0, 0.0, 0.0, 0, 0, {"WINNER": 0, "DEAD HEAT": 0, "LOSER": 0, "REMOVED": 0}
    for row in rows:
        race = races.get(row["market_id"])
        if not race:
            continue
        winners, removed = race[3], race[4]
        if row["selection"] in removed:
            state = "REMOVED"
        elif row["selection"] in winners:
            state = "WINNER" if len(winners) == 1 else "DEAD HEAT"
        else:
            state = "LOSER"
        states[row["ticket_id"]] = state
        count[state] += 1
        if state != "REMOVED":
            gain = -1.0 if state == "LOSER" else (row["price_taken"] or 0) / len(winners) - 1
            staked += row["stake"]
            cash += row["stake"] * (gain * (1 - float(row["rate"] or 0)) if gain > 0 else gain)
        if state == "LOSER":
            net, run = net - 1, run + 1
            worst = max(worst, run)
        elif state != "REMOVED":
            net, run = net + (row["price_taken"] or 0) / len(winners) - 1, 0
    return states, {"locks": len(rows), "resulted": len(states), "won": count["WINNER"],
                    "dead_heats": count["DEAD HEAT"], "lost": count["LOSER"], "void": count["REMOVED"],
                    "waiting": len(rows) - len(states), "net_units": round(net, 2), "net_dollars": round(cash, 2),
                    "staked_dollars": round(staked, 2), "worst_run": worst,
                    "without_evidence": sum(not row["saved"] for row in rows)}


def scoreboard(conn):
    """Each track on the races where the sporting read exists, and the market on all."""
    races = resulted(conn)
    every, shared, sports = [], {key: [] for key, _ in TRACKS}, {}
    held = load(conn, [r[0] for r in races])
    for market_id, sport, start, winners, removed in races:
        found = {k: without(p, removed) for k, p in tracks_from(held[market_id], start).items()} if winners else {}
        if not found or not all(w in found["market"] for w in winners):
            continue
        scores = {key: score(p, winners) for key, p in found.items() if p}
        every.append(scores["market"])
        sports.setdefault(sport, []).append(scores["market"])
        if "sport" in scores:
            for key in scores:
                shared[key].append(scores[key])

    def row(name, scores):
        n = len(scores)
        return {"name": name, "races": n,
                "top_pick_won": round(100 * sum(s[2] for s in scores) / n, 1) if n else None,
                "log_loss": round(sum(s[0] for s in scores) / n, 3) if n else None,
                "brier": round(sum(s[1] for s in scores) / n, 3) if n else None}

    states, held_record = record(conn)
    return {"recorded": len(races), "all_races": row("Market only, every race", every),
            "same_races": [row(name, shared[key]) for key, name in TRACKS if shared[key]],
            "by_sport": [row(sport, scores) for sport, scores in sorted(sports.items())],
            "locks": states, "record": held_record, "round": round_tests(conn, states)}


def verdict(conn, ticket_id):
    """The case for and against one pick, put together by rules from stored figures."""
    found = store.rows(conn, "SELECT t.*, m.event_start_utc FROM trial_ticket t JOIN market m "
                             "ON m.market_id = t.market_id WHERE t.ticket_id = ?", (ticket_id,))
    if not found:
        return None
    t = found[0]
    start = t["event_start_utc"] or engine.now_utc()
    pick, market_id = t["selection"], t["market_id"]
    held = load(conn, [market_id])[market_id]
    q = tracks_from(held, start).get("market", {})
    even = 1 / len(q) if q else None
    supporting, against, missing = [], [], []
    if pick in q:
        supporting.append(f"The market gives it {q[pick]:.0%}; an even field would be {even:.0%}.")
    reads = _agents(held, start, "win_prob")
    sporting = {a: r for a, r in reads.items() if a.endswith(("_FORM", "_STRUCTURE")) or a == "WEATHER"}
    for agent, read in sorted(sporting.items()):
        if pick in read and read:
            level = 1 / len(read)
            label = "Form" if agent.endswith("_FORM") else "Set-up" if agent.endswith("_STRUCTURE") else "Conditions"
            line = f"{label} rule rates it {read[pick]:.0%} against an even {level:.0%}."
            (supporting if read[pick] > level else against).append(line)
    if t.get("veto_reason"):
        against.append(t["veto_reason"])
    for gate in filter(None, (t.get("gates_failed") or "").split(",")):
        against.append(f"Stopped by the {gate.replace('_', ' ')} check.")
    if not sporting:
        missing.append("No sporting read: this rests on price alone.")
    if not _agents(held, start, "ai_prob"):
        missing.append("No AI has read this race.")
    missing.append("The rules have not been fitted or proven against results.")
    return {"supporting": supporting, "against": against, "missing": missing}
