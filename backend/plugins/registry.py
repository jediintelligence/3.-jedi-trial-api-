"""The only things an agent can look at. All read-only.

Each has a schema, a time limit, a short cache and a breaker, and logs a hash
of what it answered. A source the app does not have says so; nothing is made up.
"""
import hashlib
import json
import re
import time
import uuid
from datetime import datetime, timezone

import engine
import weather

from backend import store, research

TTL, TIMEOUT, TRIPS, COOL = 60, 5, 3, 300
_cache, _fails = {}, {}


def _odds(conn, market_id):
    latest, before = {}, {}
    for runner, price, at in conn.execute(
            "SELECT runner, price, fetched_at_utc FROM quote_history WHERE market_id = ? "
            "ORDER BY fetched_at_utc", (market_id,)).fetchall():
        if runner in latest:
            before[runner] = latest[runner]["price"]
        latest[runner] = {"price": price, "fetched_at_utc": at}
    for runner, price in before.items():
        latest[runner]["previous_price"] = price
    return {"available": bool(latest), "runners": latest}


def _weather(conn, market_id):
    row = conn.execute("SELECT venue, event_start_utc FROM market WHERE market_id = ?", (market_id,)).fetchone()
    found = None
    if row and row[0] and row[1]:
        start = datetime.strptime(row[1], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        found = weather.conditions(row[0], start)
    return {"available": bool(found), "conditions": found}


def _profile(conn, market_id):
    found = store.rows(conn, "SELECT selection_id, saddlecloth, name, barrier, weight, jockey, form, "
                             "form_record FROM runner WHERE market_id = ? ORDER BY saddlecloth", (market_id,))
    field = conn.execute("SELECT runners FROM field_snapshot WHERE market_id = ? ORDER BY at_utc DESC LIMIT 1",
                         (market_id,)).fetchone()
    if field:  # the names exactly as the market lists them
        names = json.loads(field[0])
        for r in found:
            r["name"] = names.get(str(r["selection_id"]), r["name"])
    return {"available": bool(found), "runners": found}


def _past(conn, market_id):
    found = _profile(conn, market_id)["runners"]
    return {"available": any(r["form_record"] for r in found),
            "runners": [{"name": r["name"], "form": r["form"], "record": r["form_record"]} for r in found]}


def _scratchings(conn, market_id):
    watched = conn.execute("SELECT 1 FROM field_snapshot WHERE market_id = ?", (market_id,)).fetchone()
    return {"available": bool(watched), "scratched": store.rows(
        conn, "SELECT runner, detected_at_utc, previous_at_utc, count_before, count_after, source "
              "FROM scratching WHERE market_id = ? ORDER BY runner", (market_id,))}


# A typed note may mention money. No agent reads that part.
MONEY = re.compile(r"\$\s*\d+(?:\.\d+)?|\b\d+\.\d{1,2}\b|\b\d+\s*/\s*\d+\b|"
                   r"\b(?:odds|favou?rite\w*|fav|pric\w+|market|short(?:er|ened)?|drift\w*|backed|paying)\b", re.I)


def _news(conn, market_id):
    found = store.rows(conn, "SELECT note, at_utc FROM card_note WHERE market_id = ? ORDER BY at_utc", (market_id,))
    found = [{**n, "note": MONEY.sub("[removed]", n["note"])} for n in found]
    return {"available": bool(found), "notes": found, "source": "typed by the owner; there is no news feed"}


def _tickets(conn, market_id):
    return store.rows(conn, "SELECT ticket_id, selection, price_taken, floor_price, gates_failed, "
                            "gates_flags FROM trial_ticket WHERE market_id = ?", (market_id,))


def _blockers(conn, market_id):
    found = _tickets(conn, market_id)
    return {"available": bool(found), "tickets": [
        {"selection": t["selection"], "floor_price": t["floor_price"], "flags": t["gates_flags"]} for t in found]}


def _gates(conn, market_id):
    found = _tickets(conn, market_id)
    return {"available": bool(found), "tickets": [
        {"selection": t["selection"], "failed": t["gates_failed"], "flags": t["gates_flags"]} for t in found]}


def _ledger(conn, market_id):
    found = store.rows(conn, "SELECT t.ticket_id, t.selection, t.price_taken, t.closing_price, r.outcome "
                             "FROM trial_ticket t JOIN trial_result r ON r.ticket_id = t.ticket_id "
                             "AND r.superseded_by IS NULL WHERE t.market_id = ?", (market_id,))
    return {"available": bool(found), "rows": found}


def _entry(function, description):
    return {"run": function, "schema": {"type": "object", "description": description, "read_only": True,
                                        "properties": {"market_id": {"type": "string"}},
                                        "required": ["market_id"], "additionalProperties": False}}


PLUGINS = {
    "get_web_research": _entry(research.read, "Sourced public fixtures, finals or track forecast"),
    "get_live_odds": _entry(_odds, "Latest stored price per runner"),
    "get_weather_track": _entry(_weather, "Estimated track and wind at the start"),
    "get_runner_profile": _entry(_profile, "Racecard rows"),
    "get_scratchings": _entry(_scratchings, "Runners gone since the last fetch"),
    "get_news_window": _entry(_news, "Notes typed on the card; no news feed"),
    "get_similar_past_runs": _entry(_past, "Recent form"),
    "run_price_blockers": _entry(_blockers, "Price floor and flags"),
    "get_gate_results": _entry(_gates, "Gate results"),
    "get_ledger_row": _entry(_ledger, "Settled rows"),
}


def _query(name, market_id):
    return store.run(lambda conn: PLUGINS[name]["run"](conn, market_id))


def run(name, market_id, allowed):
    if name not in allowed:
        raise PermissionError(f"{name} is not on this agent's sheet")
    now = time.monotonic()
    hit = _cache.get((name, market_id))
    if hit and now - hit[0] < TTL:
        return hit[1]
    count, since = _fails.get(name, (0, 0))
    if count >= TRIPS and now - since < COOL:
        return {"available": False, "note": "plugin paused after failures"}
    try:
        result = _query(name, market_id)
        if time.monotonic() - now > TIMEOUT:
            raise TimeoutError
    except Exception as exc:
        _fails[name] = (count + 1, now)
        return {"available": False, "note": f"plugin failed: {type(exc).__name__}"}
    _fails.pop(name, None)
    _cache[(name, market_id)] = (now, result)
    digest = hashlib.sha256(json.dumps(result, sort_keys=True, default=str).encode()).hexdigest()
    store.run(lambda conn: conn.execute(
        "INSERT INTO plugin_log (log_id, plugin, response_hash, at_utc) VALUES (?,?,?,?)",
        (uuid.uuid4().hex, name, digest, engine.now_utc())))
    return result


def reset():
    _cache.clear()
    _fails.clear()
