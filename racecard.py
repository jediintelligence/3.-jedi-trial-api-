"""Racecard details from Betfair's runner metadata, over the same login as prices.

Not from racingwa.com.au: its terms forbid automated collection without written
consent. Nothing here reads results, and no lock or ticket depends on it.
"""
import re

_cache = {}  # market_id -> catalogue entry with runner metadata


def fetch(client, market_ids):
    """One request per 40 markets, and only for markets not already held."""
    wanted = [i for i in market_ids if i not in _cache]
    for start in range(0, len(wanted), 40):
        chunk = wanted[start:start + 40]
        for market in client.call("listMarketCatalogue", {
                "filter": {"marketIds": chunk},
                "marketProjection": ["RUNNER_DESCRIPTION", "RUNNER_METADATA"],
                "maxResults": len(chunk)}):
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
                     "jockey": meta.get("JOCKEY_NAME") or None, "form": meta.get("FORM") or None})
    if not any(row["barrier"] or row["weight"] or row["jockey"] for row in rows):
        raise ValueError("no barrier, weight or jockey on any runner")
    return rows


def store(conn, markets, details):
    """Save what parses. A market that does not is logged and otherwise left alone."""
    parsed, saved = 0, []
    for m in markets:
        market_id = m["market_id"]
        try:
            _, distance, race_class = race(m["market_name"])
            with conn:
                conn.execute("UPDATE market SET distance_m = ?, race_class = ? WHERE market_id = ?",
                             (distance, race_class, market_id))
            rows = runners(m["sport"], details[market_id])
            with conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO runner VALUES (:market_id, :selection_id, :saddlecloth, "
                    ":name, :barrier, :weight, :weight_units, :jockey, :form)",
                    [{"market_id": market_id, **row} for row in rows])
            parsed += 1
            saved += rows
        except Exception as exc:
            print(f"[racecard] RACECARD_PARSE_FAILED market={market_id} ({type(exc).__name__})", flush=True)
    counts = ", ".join(f"{k} {sum(1 for r in saved if r[k] is not None)}"
                       for k in ("barrier", "weight", "jockey", "form"))
    print(f"[racecard] {parsed} of {len(markets)} markets; {len(saved)} runners: {counts}", flush=True)
    return parsed
