"""The paper record in one small answer: the money line, each day, where it was won and
lost, every pick, and the legs of today's Big 5. Counted from stored rows; writes nothing."""
import json
from datetime import datetime, timedelta, timezone

from backend import boards, coach, evidence, markets, store, top20

PICKS, RUNNING = 500, timedelta(hours=30)  # picks sent, newest first; how long a started pick still counts as running
SHORT = ("under $2", "$2 to $3", "$3 and up")  # the same groups as coach.BANDS, short enough for a phone


def _day(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(boards.PERTH).strftime("%Y-%m-%d")


def build(conn, now=None):
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime(boards.FORMAT)
    states, total = evidence.record(conn)
    heads = {r[0]: len(r[3]) for r in evidence.resulted(conn)}
    rows = store.rows(conn, "SELECT t.ticket_id AS id, t.market_id, t.selection AS runner, t.price_taken AS price, t.stake, "
                            "t.chain_seq, m.sport, m.venue AS event, m.race_no, m.event_start_utc AS start, "
                            "(SELECT o.commission_rate FROM operator_registry o WHERE o.operator_id = t.operator_id) AS rate "
                            "FROM trial_ticket t JOIN display_market m ON m.market_id = t.market_id "
                            "WHERE t.market_type <> 'FUTURES' AND (t.chain_seq IS NOT NULL OR (m.event_start_utc > ? "
                            "AND m.sport IN ('TB','HRN','GRY'))) ORDER BY m.event_start_utc, t.ticket_id", (stamp,))
    picks, line, days, grid, money = [], [], {}, {}, 0.0
    for r in rows:
        state = states.get(r["id"]) if r["chain_seq"] is not None else None
        net = None
        if state == "REMOVED":
            net = 0.0
        elif state:
            gain = -1.0 if state == "LOSER" else (r["price"] or 0) / max(1, heads.get(r["market_id"], 1)) - 1
            net = r["stake"] * (gain * (1 - float(r["rate"] or 0)) if gain > 0 else gain)
        if state and state != "REMOVED":
            won = state != "LOSER"
            money += net
            line.append([r["start"], round(money, 2)])
            band = next(i for i, (top, _) in enumerate(coach.BANDS) if (r["price"] or 0) < top)
            for group in (days.setdefault(_day(r["start"]), [0, 0, 0.0]), grid.setdefault((r["sport"], band), [0, 0, 0.0])):
                group[0] += 1
                group[1] += won
                group[2] += net
        picks.append({"id": r["id"], "runner": r["runner"], "sport": r["sport"], "event": r["event"], "race_no": r["race_no"],
                      "start": r["start"], "price": r["price"] if r["chain_seq"] is not None else None, "stake": r["stake"],
                      "locked": r["chain_seq"] is not None, "state": state, "net": None if net is None else round(net, 2)})
    count = lambda g: {"bets": g[0], "won": g[1], "net_dollars": round(g[2], 2)}
    return {"at_utc": stamp, "total": total, "line": line, "picks": picks[::-1][:PICKS],
            "days": [{"day": d, **count(g)} for d, g in sorted(days.items())],
            "grid": [{"sport": s, "name": markets.NAMES.get(s, s), "band": SHORT[b], **count(g)} for (s, b), g in sorted(grid.items())],
            "big": big(conn, now), "tests": evidence.round_tests(conn, states)}


def big(conn, now):
    """The Big 5 kept today, or yesterday's until today's are, with how each leg stands."""
    local = now.astimezone(boards.PERTH)
    for back in (0, 1):
        day = (local - timedelta(days=back)).strftime("%Y-%m-%d")
        found = conn.execute("SELECT note FROM coach_note WHERE ticket_id = ?", ("TOP-" + day,)).fetchone()
        kept = json.loads(found[0]).get("big", {}) if found else {}
        if kept:
            break
    else:
        return None
    ids = sorted({m for listed in kept.values() for _, _, legs in listed for m, _ in legs})
    marks = ",".join("?" * len(ids))
    about = {r["market_id"]: r for r in store.rows(conn, "SELECT market_id, sport, venue AS event, race_no, event_start_utc AS start "
                                                         f"FROM display_market WHERE market_id IN ({marks})", tuple(ids))}
    results = {(r[0], top20._bare(r[1])): r[2] for r in conn.execute(
        f"SELECT market_id, runner, status FROM race_result WHERE market_id IN ({marks})", tuple(ids)).fetchall()}

    def multi(p, price, legs):
        shown = []
        for market_id, runner in legs:
            info = about.get(market_id, {})
            shown.append({"runner": runner, "sport": info.get("sport"), "event": info.get("event"), "race_no": info.get("race_no"),
                          "start": info.get("start"), "state": results.get((market_id, top20._bare(runner)))})
        said = [leg["state"] for leg in shown]
        state = "lost" if "LOSER" in said else "won" if all(s == "WINNER" for s in said) else "void" if "REMOVED" in said else "alive"
        return {"p": p, "price": price, "legs": sorted(shown, key=lambda leg: leg["start"] or ""), "state": state}
    return {"day": day, "lists": {name: [multi(*m) for m in listed] for name, listed in kept.items()}}
