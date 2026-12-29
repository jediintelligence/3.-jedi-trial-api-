"""Read-only reports from what is already stored. Nothing here changes a pick."""
import csv
import io
import json
import math
from datetime import datetime, timedelta, timezone

import fusion

from backend import evidence, markets, store

FORMAT = "%Y-%m-%dT%H:%M:%SZ"
BANDS = ((2, "$1.01 to $2"), (3, "$2 to $3"), (5, "$3 to $5"), (8, "$5 to $8"), (12, "$8 to $12"),
         (20, "$12 to $20"), (10 ** 9, "over $20"))
LEADS = ((15, "under 15 min"), (60, "15 to 60 min"), (360, "1 to 6 hours"), (10 ** 9, "over 6 hours"))
APART = 0.10  # how far the sporting view must sit above the market to be listed


def _when(text):
    return datetime.strptime(text, FORMAT).replace(tzinfo=timezone.utc)


def _title(venue, race, name):
    return " ".join(str(x) for x in (venue, f"R{race}" if race else None) if x) or name or ""


def stopped(conn, now):
    """Why picks were stopped in the last two days: the latest entry for each market."""
    latest = {}
    for market_id, at, runner, failed, venue, race, name in conn.execute(
            "SELECT g.market_id, g.at_utc, g.runner, g.failed, m.venue, m.race_no, m.market_name FROM gate_log g "
            "JOIN market m ON m.market_id = g.market_id WHERE g.at_utc > ? ORDER BY g.at_utc",
            ((now - timedelta(days=2)).strftime(FORMAT),)).fetchall():
        latest[market_id] = (at, _title(venue, race, name), runner, failed or "")
    counts = {}
    for _, _, _, failed in latest.values():
        for gate in filter(None, failed.split(",")):
            counts[gate] = counts.get(gate, 0) + 1
    rows = sorted((x for x in latest.values() if x[3]), reverse=True)[:12]
    return {"checked": len(latest), "passed": sum(not x[3] for x in latest.values()),
            "counts": sorted(([k.replace("_", " "), n] for k, n in counts.items()), key=lambda r: -r[1]),
            "latest": [{"race": t, "runner": r, "why": f.replace(",", ", ").replace("_", " ")} for _, t, r, f in rows]}


def price_spread(conn):
    """How often a market's prices pass the spread check, by how long before the start."""
    books = {}
    for market_id, sport, start, at, price in conn.execute(
            "SELECT q.market_id, m.sport, m.event_start_utc, q.fetched_at_utc, q.price FROM quote_history q "
            "JOIN display_market m ON m.market_id = q.market_id WHERE m.market_type = 'MATCH'").fetchall():
        books.setdefault((market_id, sport, start, at), []).append(price)
    found = {}
    for (_, sport, start, at), prices in books.items():
        minutes = (_when(start) - _when(at)).total_seconds() / 60
        if minutes < 0 or len(prices) < 2:
            continue
        lead = next(i for i, (top, _) in enumerate(LEADS) if minutes <= top)
        cell = found.setdefault((sport, lead), [0, 0])
        cell[0] += markets.book_ok(prices)
        cell[1] += 1
    return [{"sport": sport, "lead": LEADS[lead][1], "passed": ok, "of": n}
            for (sport, lead), (ok, n) in sorted(found.items())]


def calibration(conn):
    """Against recorded winners: by price band, how often runners won and how often
    the market said they would; and the favourite by field size."""
    bands, fields = {}, {}
    races = evidence.resulted(conn)
    held = evidence.load(conn, [r[0] for r in races])
    for market_id, _, start, winners, removed in races:
        prices = evidence._prices(held[market_id], start)
        q = evidence.without(evidence.tracks_from(held[market_id], start).get("market", {}), removed)
        if not winners or not q or not all(w in q for w in winners):
            continue
        for runner, p in q.items():
            band = next(i for i, (top, _) in enumerate(BANDS) if prices[runner][0] <= top)
            cell = bands.setdefault(band, [0, 0, 0.0])
            cell[0] += 1
            cell[1] += (runner in winners) / len(winners)
            cell[2] += p
        size = "2 runners" if len(q) == 2 else "3 to 7" if len(q) < 8 else "8 to 11" if len(q) < 12 else "12 or more"
        cell = fields.setdefault(size, [0, 0])
        cell[0] += 1
        cell[1] += evidence.score(q, winners)[2]
    return {"bands": [{"band": BANDS[i][1], "runners": n, "won": round(100 * w / n, 1),
                       "market_said": round(100 * s / n, 1)} for i, (n, w, s) in sorted(bands.items())],
            "fields": [{"size": k, "races": n, "favourite_won": round(100 * w / n, 1)}
                       for k, (n, w) in sorted(fields.items())]}


def disagreements(conn, now):
    """Upcoming runners the sporting view likes much more than the market. Nothing locks."""
    out = []
    ahead = conn.execute(  # only a race an agent has read can have a sporting view
        "SELECT market_id, event_start_utc, venue, race_no, market_name FROM market WHERE event_start_utc > ? "
        "AND EXISTS (SELECT 1 FROM signal s WHERE s.market_id = market.market_id)", (now.strftime(FORMAT),)).fetchall()
    held = evidence.load(conn, [r[0] for r in ahead])
    for market_id, start, venue, race, name in ahead:
        found = evidence.tracks_from(held[market_id], start)
        for runner, p in found.get("sport", {}).items():
            gap = p - found["market"].get(runner, 0)
            if gap >= APART:
                out.append({"race": _title(venue, race, name), "start_utc": start, "runner": runner,
                            "sport": round(100 * p), "market": round(100 * found["market"][runner])})
    return sorted(out, key=lambda r: r["market"] - r["sport"])[:15]


def replay(conn):
    """Rebuild each saved lock from its own snapshot and compare with what was locked."""
    out = []
    for ticket_id, body in conn.execute(
            "SELECT ticket_id, body FROM lock_evidence ORDER BY taken_at_utc DESC LIMIT 20").fetchall():
        saved = json.loads(body)
        ticket, pick = saved["ticket"], saved["ticket"]["selection"]
        q, _ = fusion.devig({r: markets.mid(b, l) for r, (b, l) in saved["prices"].items()})
        reads = {a: r for a, r in saved["reads"].items() if a.endswith(("_FORM", "_STRUCTURE")) or a == "WEATHER"}
        full = fusion.normalised(reads, q) if q else {}
        rebuilt = (fusion.pool(full, q, fusion.BETA) if full else q or {}).get(pick)
        out.append({"runner": pick, "locked": ticket["confidence"], "rebuilt": rebuilt and round(rebuilt, 4)})
    return out


def coverage(conn):
    """How much of each racing code's form data actually arrives."""
    rows = store.rows(conn, "SELECT m.sport, r.form_record, r.barrier, r.weight, r.jockey FROM runner r "
                            "JOIN market m ON m.market_id = r.market_id")
    out = {}
    for row in rows:
        cell = out.setdefault(row["sport"], [0, 0, 0, 0, 0])
        cell[0] += 1
        for i, key in enumerate(("form_record", "barrier", "weight", "jockey"), 1):
            cell[i] += row[key] is not None and row[key] != ""
    return [{"sport": sport, "runners": n, "form": round(100 * f / n), "barrier": round(100 * b / n),
             "weight": round(100 * w / n), "rider": round(100 * j / n)} for sport, (n, f, b, w, j) in sorted(out.items())]


def build(conn, now):
    return {"stopped": stopped(conn, now), "spread": price_spread(conn), "calibration": calibration(conn),
            "disagreements": disagreements(conn, now), "replay": replay(conn), "coverage": coverage(conn)}


def export(conn):
    """Every lock with its result, then every recorded winner, as CSV."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(("record", "market_id", "start_utc", "runner", "locked_price", "closing_price", "outcome"))
    for row in conn.execute(
            "SELECT t.market_id, m.event_start_utc, t.selection, t.price_taken, t.closing_price, r.outcome "
            "FROM trial_ticket t JOIN market m ON m.market_id = t.market_id LEFT JOIN trial_result r "
            "ON r.ticket_id = t.ticket_id AND r.superseded_by IS NULL WHERE t.chain_seq IS NOT NULL "
            "ORDER BY m.event_start_utc").fetchall():
        writer.writerow(("lock",) + tuple(row))
    for row in conn.execute("SELECT r.market_id, m.event_start_utc, r.runner FROM race_result r JOIN market m "
                            "ON m.market_id = r.market_id WHERE r.status = 'WINNER' ORDER BY m.event_start_utc").fetchall():
        writer.writerow(("winner", row[0], row[1], row[2], "", "", "WINNER"))
    return out.getvalue()
