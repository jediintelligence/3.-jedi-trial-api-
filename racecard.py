"""Racecard details from Betfair's runner metadata, over the same login as prices.

Not from racingwa.com.au: its terms forbid automated collection without written
consent. Nothing here reads results, and no lock or ticket depends on it.
"""
import json
import re

from backend import pool

_cache = {}  # market_id -> catalogue entry with runner metadata

# Fields the feature sets ask for that Betfair's runner metadata does not carry.
ABSENT = ("track_condition",)


def form_record(text):
    """A form string such as "1x0-32" as a record. Oldest run first.

    A digit is a finishing place (0 is 10th or worse), x a spell, - or / a new
    season; any other letter is kept as a run with no finishing place.
    """
    if not text or not str(text).strip():
        return None
    runs, spells = [], 0
    for mark in str(text).strip().lower():
        if mark.isdigit():
            runs.append({"place": int(mark) or 10, "code": mark})
        elif mark == "x":
            spells += 1
        elif mark.isalpha():
            runs.append({"place": None, "code": mark})
    if not runs:
        return None
    places = [r["place"] for r in runs if r["place"]]
    return {"runs": runs, "starts": len(runs), "spells": spells,
            "last_place": runs[-1]["place"], "wins": places.count(1),
            "top_three": sum(1 for p in places if p <= 3),
            "recent_average": round(sum(places[-4:]) / len(places[-4:]), 2) if places else None}


def fetch(client, market_ids):
    """One request per 40 markets, and only for markets not already held."""
    wanted = [i for i in market_ids if i not in _cache]
    chunks = [wanted[start:start + 40] for start in range(0, len(wanted), 40)]
    for found in pool.fetch(lambda chunk: client.call("listMarketCatalogue", {
            "filter": {"marketIds": chunk},
            "marketProjection": ["RUNNER_DESCRIPTION", "RUNNER_METADATA"],
            "maxResults": len(chunk)}), chunks):
        for market in found:
            if any(r.get("metadata") for r in market.get("runners", [])):
                _cache[market["marketId"]] = market
    held = {i: _cache[i] for i in market_ids if i in _cache}
    for gone in set(_cache) - set(market_ids):
        del _cache[gone]
    return held


def _int(text):
    return int(text) if str(text or "").strip().isdigit() else None


def _number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def race(market_name):
    """(race number, distance in metres, class) from a name like "R6 1400m CL2"."""
    found = re.match(r"R(\d+)\s+(\d+)m\b\s*(.*)$", market_name or "")
    if not found:
        return None, None, None
    return found.group(1), int(found.group(2)), found.group(3) or None


def runners(sport, detail):
    """Rows for one market. Raises ValueError if the shape is not the expected one."""
    rows = []
    for r in detail["runners"]:
        meta = r.get("metadata") or {}
        numbered = re.match(r"\s*(\d+)\.\s*(.+)$", r["runnerName"])
        saddlecloth = _int(meta.get("CLOTH_NUMBER")) or (int(numbered.group(1)) if numbered else None)
        barrier = _int(meta.get("STALL_DRAW"))
        if sport == "GRY":  # the number before the name is the box; 9 and up are reserves
            barrier = saddlecloth if saddlecloth and saddlecloth <= 8 else None
        rows.append({"selection_id": r["selectionId"], "saddlecloth": saddlecloth,
                     "name": numbered.group(2) if numbered else r["runnerName"],
                     "barrier": barrier, "weight": _number(meta.get("WEIGHT_VALUE")),
                     "weight_units": meta.get("WEIGHT_UNITS") or None,
                     "jockey": meta.get("JOCKEY_NAME") or None, "form": meta.get("FORM") or None,
                     "form_record": form_record(meta.get("FORM"))})
    if not any(row["barrier"] or row["weight"] or row["jockey"] for row in rows):
        raise ValueError("no barrier, weight or jockey on any runner")
    return rows


def store(conn, markets, details):
    """Save what parses, in one batch. A market that does not is logged and left alone."""
    parsed, saved, races, inserts = 0, [], [], []
    for m in markets:
        market_id = m["market_id"]
        try:
            _, distance, race_class = race(m["market_name"])
            races.append((distance, race_class, market_id))
            if market_id not in details:  # cards are fetched only for the next day
                continue
            rows = runners(m["sport"], details[market_id])
            inserts += [{**row, "market_id": market_id,
                         "form_record": row["form_record"] and json.dumps(row["form_record"])} for row in rows]
            parsed += 1
            saved += rows
        except Exception as exc:
            print(f"[racecard] RACECARD_PARSE_FAILED market={market_id} ({type(exc).__name__})", flush=True)
    with conn:
        conn.executemany("UPDATE market SET distance_m = ?, race_class = ? WHERE market_id = ?", races)
        conn.executemany(
            "INSERT OR REPLACE INTO runner (market_id, selection_id, saddlecloth, name, barrier, "
            "weight, weight_units, jockey, form, form_record) VALUES (:market_id, :selection_id, "
            ":saddlecloth, :name, :barrier, :weight, :weight_units, :jockey, :form, :form_record)", inserts)
    counts = ", ".join(f"{k} {sum(1 for r in saved if r[k] is not None)}"
                       for k in ("barrier", "weight", "jockey", "form", "form_record"))
    print(f"[racecard] {parsed} of {len(markets)} markets; {len(saved)} runners: {counts}; "
          f"not in source: {', '.join(ABSENT)}", flush=True)
    return parsed
