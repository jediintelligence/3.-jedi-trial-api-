"""Markets outside racing: prices only. No telemetry, so no tickets and no model."""
from datetime import timedelta

from backend import market_only, markets, store as db_store

FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_types = {}  # Betfair event type id -> sport, read once per process


def reset():
    _types.clear()


def event_types(client):
    if not _types:
        for row in client.call("listEventTypes", {"filter": {}}):
            sport = markets.EVENT_TYPES.get(row.get("eventType", {}).get("name"))
            if sport:
                _types[row["eventType"]["id"]] = sport
        missing = sorted(set(markets.EVENT_TYPES.values()) - set(_types.values()))
        print(f"[sports] event types mapped: {sorted(set(_types.values()))}; not listed: {missing}", flush=True)
    return _types


def _catalogue(client, ids, codes, window=None):
    wanted = {"eventTypeIds": ids, "marketTypeCodes": codes}
    if window:
        wanted["marketStartTime"] = window
    return client.call("listMarketCatalogue", {
        "filter": wanted, "sort": "FIRST_TO_START", "maxResults": 200,
        "marketProjection": ["EVENT", "COMPETITION", "MARKET_START_TIME", "MARKET_DESCRIPTION",
                             "RUNNER_DESCRIPTION"]})


def allowed(conn, sport, name, now):
    """Note the name as the feed gave it, and say whether it has been ticked."""
    if sport in markets.EVERY_COMPETITION:
        return True
    if not name:
        return False
    conn.execute("INSERT OR IGNORE INTO competition (sport, name, allowed, seen_at_utc) VALUES (?,?,0,?)",
                 (sport, name, now.strftime(FORMAT)))
    return bool(conn.execute("SELECT allowed FROM competition WHERE sport = ? AND name = ?",
                             (sport, name)).fetchone()[0])


def competitions(conn):
    return db_store.rows(conn, "SELECT sport, name, allowed, seen_at_utc FROM competition ORDER BY sport, name")


def collect(client, now):
    """(catalogue, books) for allowed competitions. One sport failing drops only itself."""
    found, window = {}, {"from": now.strftime(FORMAT),
                         "to": (now + timedelta(days=markets.MATCH_DAYS)).strftime(FORMAT)}
    by_sport = {}
    for type_id, sport in event_types(client).items():
        by_sport.setdefault(sport, []).append(type_id)
    for sport, ids in by_sport.items():
        try:
            listed = [(m, False) for m in _catalogue(client, ids, markets.MATCH_CODES + markets.LINE_CODES, window)]
            if sport in markets.FUTURES:
                listed += [(m, True) for m in _catalogue(client, ids, markets.FUTURES_CODES)]
        except Exception as exc:
            print(f"[sports] {sport} FETCH_FAILED ({type(exc).__name__})", flush=True)
            continue
        unticked = set()

        def keep(conn):
            for market, futures in listed:
                competition = (market.get("competition") or {}).get("name")
                if not allowed(conn, sport, competition, now):
                    unticked.add(competition)
                    continue
                # A line market's numbers are the line, not odds.
                if (market.get("description") or {}).get("bettingType") == "LINE":
                    continue
                found[market["marketId"]] = {**market, "sport": sport, "futures": futures}

        db_store.run(keep)
        if unticked:
            print(f"[sports] {sport}: unmatched: {sorted(map(str, unticked))}", flush=True)
    books = []
    ids = list(found)
    for i in range(0, len(ids), 40):
        try:
            books += client.call("listMarketBook", {
                "marketIds": ids[i:i + 40], "priceProjection": {"priceData": ["EX_BEST_OFFERS"]}})
        except Exception as exc:
            print(f"[sports] BOOK_FAILED ({type(exc).__name__})", flush=True)
    return list(found.values()), books


def _row(market, now):
    code = (market.get("description") or {}).get("marketType")
    start = str(market.get("marketStartTime") or "").replace(".000Z", "Z")
    futures = market["futures"]
    competition = (market.get("competition") or {}).get("name")
    return {"market_id": market["marketId"], "sport": market["sport"],
            "market_type": "FUTURES" if futures else "LINE" if code in markets.LINE_CODES else "MATCH",
            "event_start_utc": None if futures else start,
            "scheduled_conclusion_utc": markets.FUTURES[market["sport"]] if futures else None,
            "venue": competition if futures else (market.get("event") or {}).get("name"),
            "market_name": market.get("marketName")}


def label(name, handicap):
    return f"{name} {handicap:+g}" if handicap else name


def store(conn, catalogue, books, price_of, now):
    """Market rows and each runner's price that could be taken. Returns {sport: markets}."""
    by_id = {b["marketId"]: b for b in books}
    stamp, counts, rows = now.strftime(FORMAT), {}, []
    with conn:
        for market in catalogue:
            book = by_id.get(market["marketId"])
            row = _row(market, now)
            if not book or book.get("status") != "OPEN" or book.get("inplay"):
                continue
            if row["event_start_utc"] is not None and row["event_start_utc"] <= stamp:
                continue
            names = {r["selectionId"]: r["runnerName"] for r in market.get("runners", [])}
            prices = [(label(names[r["selectionId"]], r.get("handicap")), price_of(r)) for r in book["runners"]
                      if r.get("status") == "ACTIVE" and r["selectionId"] in names and price_of(r)]
            if not prices:
                continue
            conn.execute(
                "INSERT INTO market (market_id, sport, market_type, event_start_utc, scheduled_conclusion_utc, "
                "venue, market_name) VALUES (:market_id, :sport, :market_type, :event_start_utc, "
                ":scheduled_conclusion_utc, :venue, :market_name) ON CONFLICT(market_id) DO UPDATE SET "
                "event_start_utc = excluded.event_start_utc, venue = excluded.venue, "
                "market_name = excluded.market_name", row)
            rows += [(market["marketId"], name, price, stamp) for name, price in prices]
            if row["market_type"] != "FUTURES":
                market_only.write(conn, market["marketId"], row["market_type"], dict(prices), stamp)
            if row["market_type"] != "FUTURES":
                counts[row["sport"]] = counts.get(row["sport"], 0) + 1
        conn.executemany("INSERT OR IGNORE INTO quote_history VALUES (?, ?, ?, ?)", rows)
    return counts
