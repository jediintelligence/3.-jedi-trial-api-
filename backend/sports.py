"""Markets outside racing: prices only. No telemetry, so no tickets and no model."""
import re
from datetime import timedelta

from backend import evidence, market_only, markets, pool, store as db_store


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


def _league(sport, name):
    if sport == "NBA" and re.search(r"\bWNBL\b|\bWomen['’]?s National Basketball League\b", name or "", re.I):
        return "WNBL"
    return sport


def competitions(conn):
    rows = db_store.rows(conn, "SELECT sport, name, allowed, seen_at_utc FROM competition ORDER BY sport, name")
    for row in rows:
        row["league"] = _league(row["sport"], row["name"])
    return rows


def collect(client, now):
    """(catalogue, books) for allowed competitions. One sport failing drops only itself."""
    found, window = {}, {"from": now.strftime(FORMAT),
                         "to": (now + timedelta(days=markets.MATCH_DAYS)).strftime(FORMAT)}
    by_sport = {}
    for type_id, sport in event_types(client).items():
        by_sport.setdefault(sport, []).append(type_id)
    def listing(sport):
        ids = by_sport[sport]
        try:
            listed = [] if sport in markets.FUTURES_ONLY else [
                (m, False) for m in _catalogue(client, ids, markets.MATCH_CODES + markets.LINE_CODES, window)]
            if sport in markets.FUTURES:
                listed += [(m, True) for m in _catalogue(client, ids, markets.FUTURES_CODES)]
            return listed
        except Exception as exc:
            print(f"[sports] {sport} FETCH_FAILED ({type(exc).__name__})", flush=True)
            return []

    for sport, listed in zip(by_sport, pool.fetch(listing, by_sport)):
        unticked = set()

        def keep(conn):
            held = {r[0]: r[1] for r in conn.execute(
                "SELECT name, allowed FROM competition WHERE sport = ?", (sport,)).fetchall()}
            new = []
            for market, futures in listed:
                competition = (market.get("competition") or {}).get("name") or (
                    markets.NO_LEAGUE if sport == "COMBAT" else None)
                if competition and competition not in held:
                    held[competition] = int(markets.seeded(sport, competition))
                    new.append((sport, competition, held[competition], now.strftime(FORMAT)))
                if not held.get(competition):
                    unticked.add(competition)
                    continue
                # A line market's numbers are the line, not odds.
                if (market.get("description") or {}).get("bettingType") == "LINE":
                    continue
                found[market["marketId"]] = {**market, "sport": sport, "futures": futures}
            conn.executemany("INSERT OR IGNORE INTO competition (sport, name, allowed, seen_at_utc) "
                             "VALUES (?,?,?,?)", new)

        db_store.run(keep)
        if unticked:
            print(f"[sports] {sport}: unmatched: {sorted(map(str, unticked))}", flush=True)
    nearest = sorted((held.get("marketStartTime") or "9999", market_id)
                     for market_id, held in found.items() if held["futures"])
    futures = [market_id for _, market_id in nearest[:markets.FUTURES_CAP]]
    return list(found.values()), _books(client, futures)


def _books(client, ids):
    def book(chunk):
        try:
            return client.call("listMarketBook", {
                "marketIds": chunk, "priceProjection": {"priceData": ["EX_BEST_OFFERS"]}})
        except Exception as exc:
            print(f"[sports] BOOK_FAILED ({type(exc).__name__})", flush=True)
            return []

    return [b for part in pool.fetch(book, [ids[i:i + 40] for i in range(0, len(ids), 40)]) for b in part]


def due(client, wanted):
    """(catalogue, books) for {market_id: sport} already listed and now close to the start."""
    ids = list(wanted)
    found = client.call("listMarketCatalogue", {
        "filter": {"marketIds": ids}, "maxResults": len(ids),
        "marketProjection": ["EVENT", "COMPETITION", "MARKET_START_TIME", "MARKET_DESCRIPTION",
                             "RUNNER_DESCRIPTION"]})
    catalogue = [{**m, "sport": wanted[m["marketId"]], "futures": False}
                 for m in found if m["marketId"] in wanted]
    return catalogue, _books(client, ids)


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


HISTORY_SQL = ("INSERT OR IGNORE INTO quote_history (market_id, runner, price, fetched_at_utc, lay, matched) "
               "VALUES (?, ?, ?, ?, ?, ?)")


def store(conn, catalogue, books, now, checks=None):
    """Market rows, and each quoted runner's prices where a book came with them.
    Only a market whose back book passes gets a pick. Returns {sport: markets}."""
    by_id = {b["marketId"]: b for b in books}
    stamp, counts, rows, listed, favourites, dropped = now.strftime(FORMAT), {}, [], [], [], []
    ids = []
    for market in catalogue:
        book = by_id.get(market["marketId"])
        row = _row(market, now)
        if row["market_type"] == "LINE" and row["sport"] in markets.NO_LINES:
            continue
        if row["event_start_utc"] is not None and row["event_start_utc"] <= stamp:
            continue
        if not book:
            if row["market_type"] != "FUTURES":  # listed now, priced near the start
                listed.append(row)
                counts[row["sport"]] = counts.get(row["sport"], 0) + 1
            continue
        if book.get("status") != "OPEN" or book.get("inplay"):
            continue
        names = {r["selectionId"]: r["runnerName"] for r in market.get("runners", [])}
        if row["market_type"] == "MATCH":
            ids.append((market["marketId"], names))
        live = [r for r in book["runners"] if r.get("status") == "ACTIVE" and r["selectionId"] in names]
        quotes = {label(names[r["selectionId"]], r.get("handicap")): markets.quote(r) for r in live}
        quotes = {name: q for name, q in quotes.items() if q}
        active = len(live)
        if row["market_type"] == "LINE":
            even = markets.even_line({name: q[0] for name, q in quotes.items()})
            quotes, active = {name: quotes[name] for name in even}, len(even)
        backs = {name: q[0] for name, q in quotes.items()}
        if checks is not None and active:
            import fetcher
            checks.append(fetcher.check(market["marketId"], row["sport"], list(quotes.values()), active))
        ok = markets.book_ok(backs.values())
        if not ok:
            dropped.append((market["marketId"],))
        if not quotes:
            continue
        listed.append(row)
        rows += [(market["marketId"], name, q[0], stamp, q[1], q[2]) for name, q in quotes.items()]
        if row["market_type"] == "FUTURES" or checks is not None:
            counts[row["sport"]] = counts.get(row["sport"], 0) + 1
        if ok and row["market_type"] != "FUTURES":
            favourites.append((market["marketId"], row["market_type"], backs,
                               {name: markets.mid(q[0], q[1]) for name, q in quotes.items()}))
    with conn:
        conn.executemany(
            "INSERT INTO market (market_id, sport, market_type, event_start_utc, scheduled_conclusion_utc, "
            "venue, market_name) VALUES (:market_id, :sport, :market_type, :event_start_utc, "
            ":scheduled_conclusion_utc, :venue, :market_name) ON CONFLICT(market_id) DO UPDATE SET "
            "event_start_utc = excluded.event_start_utc, venue = excluded.venue, "
            "market_name = excluded.market_name", listed)
        stored = {row["market_id"] for row in listed}
        leagues = [(m["marketId"], _league(m["sport"], m["competition"]["name"])) for m in catalogue
                   if m["marketId"] in stored and m["sport"] == "NBA" and (m.get("competition") or {}).get("name")]
        if leagues:
            conn.executemany("INSERT INTO market_league (market_id,league) VALUES (?,?) "
                             "ON CONFLICT(market_id) DO UPDATE SET league=excluded.league", leagues)
        market_only.write_all(conn, favourites, stamp)
        conn.executemany("UPDATE trial_ticket SET gates_failed = 'book' WHERE market_id = ? AND chain_seq IS NULL",
                         dropped)
        conn.executemany(HISTORY_SQL, rows)
        for market_id, names in ids:
            evidence.keep_ids(conn, market_id, names)
        for market_id, _, backs, mids in favourites:
            runner = min(backs, key=lambda r: (backs[r], r))
            found = market_only.gates(backs, runner, mids=mids)
            evidence.log_gates(conn, market_id, runner, ",".join(found["failed"]), ",".join(found["flags"]), stamp)
    return counts
