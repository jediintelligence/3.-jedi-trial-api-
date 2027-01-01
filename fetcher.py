"""Betfair delayed-price fetcher for WA racing. Run: python fetcher.py

Env: BETFAIR_APP_KEY (delayed key), BETFAIR_USER, BETFAIR_PASS.
Makes unlocked tickets only; it never locks, settles or places a bet.
Credentials and session tokens are never printed or stored.
"""
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from statistics import median

import agent_read
import db
import engine
import fusion
import hard_gates
import racecard
import weather
from backend import boards, market_only, markets as markets_config, pool, racing_authorities, signals, sports
from backend import evidence, form_model

LOGIN_URL = "https://identitysso.betfair.com.au/api/login"  # Australia / NZ login
API = "https://api.betfair.com/exchange/betting/rest/v1.0/"
ENV = ("BETFAIR_APP_KEY", "BETFAIR_USER", "BETFAIR_PASS")
# Betfair refuses Render's address, so calls go through a relay in Sydney.
# BETFAIR_ROUTE=direct bypasses it, to diagnose a failed relay.
RELAY_URL = "https://cmylrvaimjumxpkqhshy.supabase.co/functions/v1/betfair-relay"
RELAY_REGION = "ap-southeast-2"
SESSION_MAX_AGE = 4 * 3600
UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"  # engine.py compares start times as strings

HORSES, GREYHOUNDS = "7", "4339"
WA_TIMEZONE = "Australia/Perth"
WA_VENUES = {"ascot", "belmont", "pinjarra", "bunbury", "northam", "york", "geraldton",
             "kalgoorlie", "albany", "narrogin", "gloucester park", "cannington", "mandurah"}

STAKE = fusion.PAPER_STAKE  # a FAVOURITE ticket has no staking rule of its own
OPERATOR = "betfair_au"
LONG_SHOT = 3.0  # from this price a race pick needs a fair price, not just a flag


class FetchError(Exception):
    def __init__(self, code, status=None):
        super().__init__(code)
        self.status = status


def _http(url, headers, data):
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read())
        except ValueError:
            return exc.code, None
    except ValueError:
        raise FetchError("BAD_RESPONSE") from None
    except Exception:
        raise FetchError("TRANSPORT", 0) from None


def direct():
    return os.getenv("BETFAIR_ROUTE") == "direct"


def missing_env():
    names = ENV if direct() else (*ENV, "RELAY_SECRET")
    return [name for name in names if not os.getenv(name)]


def relayed(url, headers):
    """The same request, addressed to the relay."""
    path = urllib.parse.urlsplit(url).path
    return RELAY_URL + path, {**headers, "x-relay-secret": os.getenv("RELAY_SECRET", ""),
                              "x-region": RELAY_REGION}


def _send(url, headers, data):
    if direct():
        return _http(url, headers, data)
    url, headers = relayed(url, headers)
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        try:
            reply = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as exc:
            reply = exc
        with reply:
            status, body = reply.getcode(), reply.read()
            # Only a reply Betfair itself sent carries this header.
            upstream = reply.headers.get("x-relay-upstream")
    except Exception:
        raise FetchError("TRANSPORT", 0) from None
    if not upstream:
        raise FetchError("RELAY_REFUSED", status)
    try:
        return status, json.loads(body)
    except ValueError:
        if status == 200:
            raise FetchError("BAD_RESPONSE") from None
        return status, None


class Betfair:
    def __init__(self, app_key, user, password, http=_send):
        self._key, self._user, self._password, self._http = app_key, user, password, http
        self._token, self._issued = None, 0.0

    def _session(self):
        if self._token and time.time() - self._issued < SESSION_MAX_AGE:
            return self._token
        status, body = self._http(
            LOGIN_URL,
            {"Accept": "application/json", "X-Application": self._key,
             "Content-Type": "application/x-www-form-urlencoded"},
            urllib.parse.urlencode({"username": self._user, "password": self._password}).encode())
        if status != 200 or not isinstance(body, dict) or body.get("status") != "SUCCESS":
            raise FetchError("LOGIN_FAILED", status)
        self._token, self._issued = body["token"], time.time()
        return self._token

    def call(self, method, payload, retry=True):
        status, body = self._http(
            API + method + "/",
            {"Accept": "application/json", "Content-Type": "application/json",
             "X-Application": self._key, "X-Authentication": self._session()},
            json.dumps(payload).encode())
        if status == 200 and isinstance(body, list):
            return body
        if retry and re.search("INVALID_SESSION_INFORMATION|NO_SESSION", json.dumps(body)):
            self._token = None
            return self.call(method, payload, retry=False)
        raise FetchError("API_REFUSED", status)


def _is_au(market):
    return str(market.get("event", {}).get("timezone", "")).startswith(markets_config.STATES_PREFIX) or _is_wa(market)


def collect(client, now):
    catalogue = client.call("listMarketCatalogue", {
        "filter": {"eventTypeIds": [HORSES, GREYHOUNDS], "marketCountries": ["AU"],
                   "marketTypeCodes": ["WIN"],
                   "marketStartTime": {"from": now.strftime(UTC_FORMAT),
                                       "to": (now + timedelta(hours=markets_config.RACING_HOURS)).strftime(UTC_FORMAT)}},
        "marketProjection": ["EVENT", "EVENT_TYPE", "MARKET_START_TIME", "RUNNER_DESCRIPTION"],
        "sort": "FIRST_TO_START", "maxResults": 1000})
    return {"catalogue": catalogue, "books": []}


def fetch_books(client, ids):
    chunks = [ids[i:i + 40] for i in range(0, len(ids), 40)]  # Betfair's data limit for best offers
    parts = pool.fetch(lambda chunk: client.call("listMarketBook", {
        "marketIds": chunk, "priceProjection": {"priceData": ["EX_BEST_OFFERS"]}}), chunks)
    return [b for part in parts for b in part]


def _is_wa(market):
    event = market.get("event", {})
    return (event.get("timezone") == WA_TIMEZONE
            or str(event.get("venue", "")).lower() in WA_VENUES)


def _utc(text):
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("start time without a timezone")
    return moment.astimezone(timezone.utc)


def _sport(market):
    if market["eventType"]["id"] == GREYHOUNDS:
        return "GRY"
    return "HRN" if re.search(r"\b(pace|trot)\b", market["marketName"], re.I) else "TB"


def best_back(runner):
    """The price that can be taken now, or None."""
    found = markets_config.quote(runner)
    return found[0] if found else None


def fused_price(runner):
    """The fair price from best back and best lay: one over the average of their
    two implied probabilities. Betfair is the only source so far."""
    found = markets_config.quote(runner)
    price = markets_config.mid(found[0], found[1]) if found else None
    return price if price and price > 1.0 else None


def choose(market_id, sport, runners, reader, now, vetoes=None):
    """One ticket's fields from [(selection_id, name, fair price, best back), ...] of
    every active runner: the fused pick if it fires, else the favourite. Without
    a best back the fair price stands in for it (tests only)."""
    taken = {r[0]: r[3] if len(r) > 3 else r[2] for r in runners}
    priced = [(taken[r[0]], r[1]) for r in runners if taken[r[0]]]
    if not priced:
        return None
    prices = {r[0]: r[2] for r in runners}
    result = fusion.fuse(sport, prices, reader.read(market_id, sport, list(prices), now), now, taken)
    names = {r[0]: r[1] for r in runners}
    if result and result["price"] >= LONG_SHOT and "BELOW_FLOOR" in result["flags"]:
        result = {**result, "failed": result["failed"] + ["value"], "fired": False}
    reason = (vetoes or {}).get(names[result["selection_id"]]) if result else None
    if reason:  # a hard veto: it cannot fire, so it cannot lock
        result = {**result, "failed": result["failed"] + ["skeptic_veto"], "fired": False}
    checked = {"checked": names[result["selection_id"]] if result else None,
               "flags": result["flags"] if result else [],
               "ratios": result["ratios"] if result else {}, "field": len(prices),
               "case": result["case"] if result else None, "veto_reason": reason}
    if result and (result["fired"] or result["failed"] == ["value"]):  # a poor price does not change the chance
        return {**checked, "selection": names[result["selection_id"]], "fused_price": result["price"],
                "source": "FUSION", "confidence": result["confidence"],
                "floor_price": result["floor_price"], "stake": result["stake"], "failed": result["failed"] if not result["fired"] else [],
                "stub": int(result["stub"])}
    price, selection = min(priced)
    return {**checked, "selection": selection, "fused_price": price, "source": "FAVOURITE",
            "confidence": None, "floor_price": None, "stake": STAKE,
            "failed": result["failed"] if result else ["no reads"], "stub": 0}


def reader_for(payload, cards, conditions):
    """The reader for this cycle."""
    names = {m["marketId"]: m.get("marketName") for m in payload["catalogue"]}
    return agent_read.reader_for(cards, names, conditions)


def forecasts(catalogue):
    """{market_id: conditions} for WA markets. A failed venue is logged and skipped."""
    out, refused = {}, {}
    for m in catalogue:
        if not _is_wa(m):
            continue
        venue = m.get("event", {}).get("venue")
        if venue in refused:  # one try per venue per cycle
            continue
        try:
            found = weather.conditions(venue, _utc(m["marketStartTime"]))
        except Exception as exc:
            refused[venue] = f"{type(exc).__name__} {getattr(exc, 'code', '')}".strip()
            print(f"[weather] WEATHER_FETCH_FAILED venue={venue} ({refused[venue]})", flush=True)
            continue
        if found:
            out[m["marketId"]] = found
            print(f"[weather] {venue} {m.get('marketName')}: rain {found['rain_mm']} mm, "
                  f"wind {found['wind_kmh']} km/h, estimated {found['track']}", flush=True)
    return out


def fetch_sports(conn, client, now):
    """The other sports' catalogue, and prices for futures, which have no start time
    to come inside 30 minutes of. Never costs the racing."""
    try:
        catalogue, books = sports.collect(client, now)
        counts = sports.store(conn, catalogue, books, now)
        print(f"[sports] markets listed: {counts or 'none'}", flush=True)
    except Exception as exc:
        print(f"[sports] FAILED ({type(exc).__name__})", flush=True)


def has_form(sport, market_id, cards):
    try:
        return any(r["form_record"] for r in racecard.runners(sport, cards[market_id]))
    except Exception:
        return False


def dog_ticket(runners, venue, name, start):
    """The likeliest greyhound on price, box and starts, only at a fair price or better."""
    ticket = price_ticket(runners)
    if not ticket:
        return None
    found = form_model.dog(runners, venue, name, start)
    if not found:
        return {**ticket, "failed": [f for f in ticket["failed"] if f != "value"] + ["value"]}
    runner, chance, gain = found
    prices = {r[1]: r[3] for r in runners}
    gated = market_only.gates(prices, runner, mids={r[1]: r[2] for r in runners})
    floor = math.ceil(100 / chance) / 100
    return {**ticket, "selection": runner, "checked": runner, "fused_price": prices[runner],
            "confidence": round(chance, 4), "floor_price": floor,
            "failed": gated["failed"] + (["value"] if gain < form_model.FAIR else []),
            "flags": [market_only.FLAG, "FORM"] + (["BELOW_FLOOR"] if prices[runner] < floor else [])}


def price_ticket(runners):
    """A market-only ticket: the favourite, gated on price arithmetic alone."""
    prices = {r[1]: r[3] for r in runners if r[3]}
    if len(prices) < 2 or len(prices) < len(runners):
        return None
    runner = min(prices, key=lambda r: (prices[r], r))
    found = market_only.gates(prices, runner, mids={r[1]: r[2] for r in runners if r[2]})
    return {"selection": runner, "fused_price": prices[runner], "source": "FAVOURITE",
            "confidence": found["p"], "floor_price": found["floor"], "stake": fusion.PAPER_STAKE,
            "failed": found["failed"] + (["value"] if LONG_SHOT <= prices[runner] < found["floor"] else []),
            "flags": found["flags"], "checked": runner, "stub": 0,
            "ratios": {}, "field": len(prices), "case": None, "veto_reason": None, "agents": "[]"}


def parse(payload, now, reader=None, cards=None, agents=None):
    """(markets, tickets). One ticket per open market."""
    reader = reader or reader_for(payload, cards or {}, {})
    books = {b["marketId"]: b for b in payload["books"]}
    markets, tickets = [], []
    for m in payload["catalogue"]:
        if not _is_au(m) or racing_authorities.out(_sport(m), m.get("event", {}).get("timezone")):
            continue
        start = _utc(m["marketStartTime"])
        market_id = m["marketId"]
        name = m.get("marketName")
        race = re.match(r"R(\d+)\b", name or "")
        markets.append({"market_id": market_id, "sport": _sport(m),
                        "event_start_utc": start.strftime(UTC_FORMAT),
                        "venue": m.get("event", {}).get("venue"),
                        "race_no": race.group(1) if race else None, "market_name": name})
        book = books.get(market_id)
        if (start <= now or start > now + timedelta(hours=markets_config.TICKET_HOURS) or not book
                or book.get("status") != "OPEN" or book.get("inplay")):
            continue
        names = {r["selectionId"]: r["runnerName"] for r in m.get("runners", [])}
        runners = [(r["selectionId"], names[r["selectionId"]], fused_price(r), best_back(r))
                   for r in book["runners"]
                   if r.get("status") == "ACTIVE" and r["selectionId"] in names]
        sport = markets[-1]["sport"]
        if not markets_config.book_ok(r[3] for r in runners if r[3]):
            continue
        if sport in markets_config.NEEDS_FORM and not has_form(sport, market_id, cards or {}):
            ticket = (dog_ticket(runners, markets[-1]["venue"], name, start) if sport == "GRY"
                      else price_ticket(runners))
            if ticket:
                tickets.append({"ticket_id": f"BF-{market_id}", "market_id": market_id, **ticket})
            continue
        vetoes = agents.vetoes(market_id) if agents else {}
        ticket = choose(market_id, sport, runners, reader, now, vetoes)
        if ticket and agents and ticket["source"] == "FUSION" and agents.skeptic(market_id, ticket["selection"]):
            ticket = choose(market_id, sport, runners, reader, now, agents.vetoes(market_id))
        if ticket and agents:
            ticket["agents"] = agents.contributors(market_id)
        if ticket:
            tickets.append({"ticket_id": f"BF-{market_id}", "market_id": market_id, **ticket})
    return markets, tickets


def report_agents(payload, reader, markets):
    """Log how many markets each agent could read, and why a book is incomplete."""
    if isinstance(reader, agent_read.StubReader):
        return
    for b in payload["books"]:
        live = [r for r in b["runners"] if r.get("status") == "ACTIVE"]
        mids = {r["selectionId"]: fused_price(r) for r in live}
        total = sum(1 / p for p in mids.values() if p)
        if total > fusion.OVERROUND_WARN and all(mids.values()):
            print(f"[price] WARN {b['marketId']}: full book {total:.3f} above "
                  f"{fusion.OVERROUND_WARN}", flush=True)
        print(f"[price] {b['marketId']}: {sum(1 for p in mids.values() if p)} of {len(mids)} priced, "
              f"averaged book {total:.3f}, de-vig {'used' if fusion.devig(mids)[0] else 'not used'}",
              flush=True)
    active = {b["marketId"]: [r["selectionId"] for r in b["runners"] if r.get("status") == "ACTIVE"]
              for b in payload["books"]}
    by_sport = {}
    for m in markets:
        probs = reader.read(m["market_id"], m["sport"], active.get(m["market_id"], []), None).probs
        total, counts = by_sport.setdefault(
            m["sport"], [0, dict.fromkeys(agent_read.agents_for(m["sport"]), 0)])
        by_sport[m["sport"]][0] = total + 1
        for agent in probs:
            counts[agent] += 1
    for sport, (total, counts) in by_sport.items():
        print(f"[agents] {sport}, {total} markets, reads per agent: {counts}", flush=True)


def report_separation(tickets):
    """Log every read runner's fused probability against an even share of the field."""
    everyone = []
    for t in tickets:
        ratios = sorted(t["ratios"].values(), reverse=True)
        everyone += ratios
        print(f"[separation] {t['market_id']} n={t['field']} needs {fusion.separation_needed(t['field'])} "
              f"read={len(ratios)}: {' '.join(f'{r:.2f}' for r in ratios)}", flush=True)
    passing = ", ".join(f"{sum(r >= x for r in everyone)} at {x:.2f}" for x in (1.25, 1.40, 1.55))
    print(f"[separation] {len(everyone)} of {sum(t['field'] for t in tickets)} runners read in "
          f"{len(tickets)} markets; pass: {passing}", flush=True)


def store_markets(conn, markets):
    with conn:
        conn.executemany(MARKET_SQL, markets)


def store_states(conn, payload):
    with conn:
        racing_authorities.remember_all(conn, [
            (m["marketId"], m.get("event", {}).get("timezone"), m.get("event", {}).get("venue"))
            for m in payload["catalogue"] if _is_au(m)])


MARKET_SQL = ("INSERT INTO market (market_id, sport, market_type, event_start_utc, "
              "venue, race_no, market_name) VALUES (:market_id, :sport, 'MATCH', "
              ":event_start_utc, :venue, :race_no, :market_name) "
              "ON CONFLICT(market_id) DO UPDATE SET sport = excluded.sport, "
              "event_start_utc = excluded.event_start_utc, "
              "venue = COALESCE(excluded.venue, market.venue), "
              "race_no = COALESCE(excluded.race_no, market.race_no), "
              "market_name = COALESCE(excluded.market_name, market.market_name)")


def store(conn, markets, tickets, now):
    with conn:
        conn.execute("CREATE TABLE IF NOT EXISTS quote (ticket_id TEXT PRIMARY KEY, "
                     "fused_price REAL NOT NULL, fetched_at_utc TEXT NOT NULL)")
        conn.executemany(MARKET_SQL, markets)
        # chain_seq is set only by lock_ticket, so a locked row is left alone.
        locked = {r[0] for r in conn.execute(
            "SELECT ticket_id FROM trial_ticket WHERE chain_seq IS NOT NULL").fetchall()}
        open_ = [t for t in tickets if t["ticket_id"] not in locked]
        conn.executemany(
            "INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, "
            "selection, stake, selection_source, confidence, floor_price, stub, gates_failed, gates_pick, gates_flags, agents, veto_reason) "
            "VALUES (?, ?, 'MATCH', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(ticket_id) DO UPDATE SET selection = excluded.selection, "
            "selection_source = excluded.selection_source, stake = excluded.stake, "
            "confidence = excluded.confidence, floor_price = excluded.floor_price, "
            "stub = excluded.stub, gates_failed = excluded.gates_failed, "
            "gates_pick = excluded.gates_pick, gates_flags = excluded.gates_flags, "
            "agents = excluded.agents, veto_reason = excluded.veto_reason "
            "WHERE trial_ticket.chain_seq IS NULL",
            [(t["ticket_id"], t["market_id"], OPERATOR, t["selection"], t.get("stake", STAKE),
              t["source"], t.get("confidence"), t.get("floor_price"), t.get("stub", 0),
              ",".join(t["failed"]) if "failed" in t else None, t.get("checked"), ",".join(t.get("flags") or []),
              t.get("agents"), t.get("veto_reason")) for t in open_])
        stamp = now.strftime(UTC_FORMAT)
        conn.executemany("INSERT OR REPLACE INTO quote VALUES (?, ?, ?)",
                         [(t["ticket_id"], t["fused_price"], stamp) for t in open_])
    return len(open_)


def store_history(conn, payload, markets, now):
    """The price that could be taken for every active runner of every open market."""
    books = {b["marketId"]: b for b in payload["books"]}
    catalogue = {m["marketId"]: m for m in payload["catalogue"]}
    stamp, rows = now.strftime(UTC_FORMAT), []
    for market in markets:
        market_id = market["market_id"]
        book = books.get(market_id)
        if (market["event_start_utc"] <= stamp or not book or book.get("status") != "OPEN"
                or book.get("inplay")):
            continue
        names = {r["selectionId"]: r["runnerName"] for r in catalogue[market_id].get("runners", [])}
        for r in book["runners"]:
            found = markets_config.quote(r)
            if found and r.get("status") == "ACTIVE" and r["selectionId"] in names:
                rows.append((market_id, names[r["selectionId"]], found[0], stamp, found[1], found[2]))
    with conn:
        conn.executemany(sports.HISTORY_SQL, rows)
    return len(rows)


def report_boards(conn, now):
    try:
        for horizon in boards.HORIZONS:
            best = boards.build(conn, horizon, now, 0.05)["best"]
            mix = Counter(s for row in best for s in row["sports"])
            print(f"[boards] best {horizon}: {len(best)} rows, {sum(not r['market_only'] for r in best)} model; "
                  f"{', '.join(f'{s} {n}' for s, n in sorted(mix.items())) or 'empty'}", flush=True)
    except Exception as exc:
        print(f"[boards] FAILED ({type(exc).__name__})", flush=True)


def prepare_agents(conn, payload, cards, now):
    """Put what the agents read in place, then run them. None on any failure:
    the picks are then made without them."""
    try:
        markets, _ = parse(payload, now, agent_read.reader_for({}))
        store_markets(conn, markets)
        try:
            ahead = (now + timedelta(hours=markets_config.TICKET_HOURS)).strftime(UTC_FORMAT)  # cards cover a day
            racecard.store(conn, [m for m in markets if m["event_start_utc"] <= ahead], cards)
        except Exception as exc:
            print(f"[racecard] RACECARD_PARSE_FAILED ({type(exc).__name__})", flush=True)
        try:
            found = signals.field_changes(conn, payload, markets, now)
            if found:
                print(f"[field] {found} scratching(s) seen", flush=True)
            store_history(conn, payload, markets, now)
        except Exception as exc:
            print(f"[field] FAILED ({type(exc).__name__})", flush=True)
        if hard_gates.stub_allowed():
            return None
        no_form = {m["market_id"] for m in markets if m["sport"] in markets_config.NEEDS_FORM
                   and not has_form(m["sport"], m["market_id"], cards)}
        return signals.Cycle([m for m in markets if m["market_id"] not in no_form], now)
    except Exception as exc:
        print(f"[agents] FAILED ({type(exc).__name__}); picks made without them", flush=True)
        return None


last_governor = None  # the governor's answer to the latest run(), as given


def run(conn, client, now=None, now_epoch=None):
    """Return (ok, message). One governor cycle covers every Betfair request."""
    began = time.monotonic()
    now = now or datetime.now(timezone.utc)
    got = {}

    def fetch():
        try:
            got["payload"] = collect(client, now)
        except FetchError as exc:
            # engine.py treats other 4xx codes as success, so raise for those.
            if exc.status is not None and (exc.status in (0, 402) or exc.status >= 500):
                return exc.status
            raise RuntimeError(str(exc)) from None
        except Exception as exc:
            raise RuntimeError(type(exc).__name__) from None
        return 200

    global last_governor
    _perth_cycles(conn, now)
    state = last_governor = engine.check_governor_and_poll(conn, fetch, now_epoch=now_epoch)
    if state != "OK":
        return False, state
    _tally(conn, now, "cycle_ok", 0.002)
    try:
        markets, _ = parse(got["payload"], now, agent_read.reader_for({}))
        store_markets(conn, markets)
        store_states(conn, got["payload"])
        fetch_sports(conn, client, now)
        for m in got["payload"]["catalogue"]:
            if _is_wa(m):  # public market data only, to check the venue filter
                event = m.get("event", {})
                print(f"[quotes] market venue={event.get('venue')} | name={m.get('marketName')} | "
                      f"start_utc={m['marketStartTime']} | tz={event.get('timezone')}", flush=True)
        named = sum(1 for m in markets if m["venue"] and m["race_no"])
        print(f"[quotes] venue and race stored for {named} of {len(markets)} markets", flush=True)
        print(f"[quotes] CATALOGUE TOOK {time.monotonic() - began:.0f} s", flush=True)
    except Exception as exc:
        return False, f"STORE_FAILED:{type(exc).__name__}"
    return True, f"{len(markets)} AU racing markets listed"


RACING = ("TB", "GRY", "HRN")


def _perth_cycles(conn, now):
    """The cycle allowance resets at Perth midnight. The governor counts by UTC
    day, so it is given today's Perth count before it decides."""
    day = now.astimezone(boards.PERTH).strftime("%Y-%m-%d")
    used = conn.execute("SELECT COUNT(*) FROM fetch_log WHERE day_awst = ? AND kind = 'cycle_ok'",
                        (day,)).fetchone()[0]
    with conn:
        conn.execute("UPDATE quote_governor SET daily_cycles_used = ?, last_reset_date_utc = ? WHERE id = 1",
                     (used, engine.today_utc()))


def _other_sport(conn, now, first_sport, taken):
    """{market_id: (sport, start)} for the nearest markets of one other sport."""
    until = now + timedelta(hours=markets_config.OTHER_SPORT_HOURS)
    rows = [r for r in conn.execute(
        "SELECT market_id, sport, event_start_utc FROM market WHERE market_type <> 'FUTURES' "
        "AND event_start_utc > ? AND event_start_utc <= ? ORDER BY event_start_utc, market_id",
        (now.strftime(UTC_FORMAT), until.strftime(UTC_FORMAT))).fetchall()
        if r[1] != first_sport and r[0] not in taken]
    conn.commit()
    same = [r for r in rows if r[1] == rows[0][1]][:markets_config.PULL_OTHER_SPORT] if rows else []
    return {r[0]: (r[1], r[2]) for r in same}


def _held(conn):
    """Markets with a locked paper ticket."""
    found = {r[0] for r in conn.execute("SELECT market_id FROM trial_ticket WHERE chain_seq IS NOT NULL")}
    conn.commit()
    return found


def _wanted(conn, now):
    """Markets that are on a board."""
    on = set()
    for horizon in boards.HORIZONS:
        built = boards.build(conn, horizon, now, 0.05)
        on |= {row["market_id"] for row in built["singles"]}
        on |= {leg["market_id"] for row in built["multis"] + built["best"] for leg in row["legs"]}
    conn.commit()
    return on


def _spend(conn, now):
    """Count one price pull in the governor, or say why there is none."""
    from backend import ondemand  # it imports this module
    credits, hard = conn.execute("SELECT credits_remaining, hard_stop FROM quote_governor WHERE id = 1").fetchone()
    if hard or credits <= 100:
        return "this month's fetch limit is reached"
    day = now.astimezone(boards.PERTH).strftime("%Y-%m-%d")
    if ondemand.pulls_used(conn, day) >= markets_config.PRICE_PULLS_A_DAY:
        return "today's price pulls are used"
    last = conn.execute("SELECT MAX(at_epoch) FROM fetch_log WHERE kind = 'price'").fetchone()[0]
    if last and now.timestamp() - last < markets_config.PRICE_PULL_GAP_MINUTES * 60:
        return "too soon after the last price pull"
    with conn:
        ondemand._count(conn, now, "price")
    return None


def _tally(conn, now, kind, later=0.0):
    """Note a skipped or failed pull in the fetch log."""
    with conn:
        conn.execute("INSERT OR IGNORE INTO fetch_log (at_epoch, day_awst, kind) VALUES (?,?,?)",
                     (now.timestamp() + later, now.astimezone(boards.PERTH).strftime("%Y-%m-%d"), kind))


def _report_pulls(conn, now):
    from backend import ondemand
    print(f"[pulls] {ondemand.counter(conn, now)}", flush=True)
    conn.commit()


def _skip(conn, now, why):
    _tally(conn, now, f"skip:{why}")
    _report_pulls(conn, now)
    return why


def price(conn, client, now=None):
    """Prices for every market inside PRICE_WINDOW_MINUTES of its start, and the
    picks made from them. No call is made when nothing is that close."""
    began = time.monotonic()
    now = now or datetime.now(timezone.utc)
    ahead = now + timedelta(minutes=markets_config.PRICE_WINDOW_MINUTES)
    found = conn.execute(
        "SELECT market_id, sport, event_start_utc FROM market WHERE market_type <> 'FUTURES' "
        "AND event_start_utc > ? AND event_start_utc <= ?",
        (now.strftime(UTC_FORMAT), ahead.strftime(UTC_FORMAT))).fetchall()
    conn.commit()
    due = {r[0]: r[1] for r in found}
    starts = {r[0]: r[2] for r in found}
    wanted = _wanted(conn, now) if due else set()
    held = _held(conn)
    order = sorted((i for i in due if i in wanted or i in held),
                   key=lambda i: (starts[i], i))[:markets_config.PULL_NEAREST]
    due = {i: due[i] for i in order}
    if not due:
        return _skip(conn, now, "nothing inside the window")
    lead = now + timedelta(minutes=markets_config.PULL_LEAD_MINUTES)
    if starts[order[0]] > lead.strftime(UTC_FORMAT):
        return _skip(conn, now, "waiting for the nearest jump")
    refused = _spend(conn, now)
    if refused:
        return _skip(conn, now, refused)
    for market_id, (sport, _) in _other_sport(conn, now, due[order[0]], due).items():
        due[market_id] = sport
    checks, written = [], 0
    racing = [i for i, sport in due.items() if sport in RACING]
    failed = False
    if racing:
        try:
            written = _price_racing(conn, client, now, racing, checks)
        except Exception:
            _tally(conn, now, "price_failed", 0.001)
            _report_pulls(conn, now)
            raise
    others = {i: sport for i, sport in due.items() if sport not in RACING}
    if others:
        try:
            catalogue, books = sports.due(client, others)
            sports.store(conn, catalogue, books, now, checks)
        except Exception as exc:
            failed = not racing
            print(f"[sports] FAILED ({type(exc).__name__})", flush=True)
    if failed:
        _tally(conn, now, "price_failed", 0.001)
    report_checks(checks)
    report_boards(conn, now)
    _report_pulls(conn, now)
    print(f"[quotes] PRICES TOOK {time.monotonic() - began:.0f} s for {len(due)} markets", flush=True)
    return f"{len(due)} priced, {written} racing tickets written"


def sweep(conn, client, now=None):
    """Price every race and match the boards could show, stalest first."""
    now = now or datetime.now(timezone.utc)
    at = lambda **ahead: (now + timedelta(**ahead)).strftime(UTC_FORMAT)
    rows = conn.execute(
        "SELECT m.market_id, m.sport, m.event_start_utc, MAX(q.fetched_at_utc) FROM market m "
        "LEFT JOIN quote_history q ON q.market_id = m.market_id "
        "WHERE m.market_type <> 'FUTURES' AND m.event_start_utc > ? AND m.event_start_utc <= ? "
        "GROUP BY m.market_id, m.sport, m.event_start_utc", (at(), at(days=7))).fetchall()
    conn.commit()
    soon = at(hours=markets_config.SWEEP_SOON_HOURS)
    often, hourly = at(minutes=-markets_config.SWEEP_SOON_MINUTES), at(minutes=-markets_config.SWEEP_LATER_MINUTES)
    due = [(last or "", start, market_id, sport) for market_id, sport, start, last in rows
           if (not last or last < (often if start <= soon else hourly))
           and (sport not in RACING or start <= at(hours=markets_config.TICKET_HOURS))]
    due = sorted(due)[:markets_config.SWEEP_CAP]
    checks, step = [], markets_config.SWEEP_BATCH
    racing = [d[2] for d in due if d[3] in RACING]
    others = [(d[2], d[3]) for d in due if d[3] not in RACING]
    for i in range(0, len(racing), step):
        try:
            _price_racing(conn, client, now, racing[i:i + step], checks)
        except Exception as exc:  # one bad batch must not stop the rest
            print(f"[sweep] RACING_FAILED ({type(exc).__name__})", flush=True)
    for i in range(0, len(others), step):
        try:
            catalogue, books = sports.due(client, dict(others[i:i + step]))
            sports.store(conn, catalogue, books, now, checks)
        except Exception as exc:
            print(f"[sweep] SPORTS_FAILED ({type(exc).__name__})", flush=True)
    good = sum(c["ok"] for c in checks)
    print(f"[sweep] asked for {len(due)} markets, {good} had a usable price", flush=True)
    return len(due), good


def check(market_id, sport, quotes, active):
    """One market's row for the report: its raw back book, whether it passes, and
    whether p x back sits within tolerance of 1/coverage for every quoted runner."""
    backs = [q[0] for q in quotes]
    if not backs:
        return {"market_id": market_id, "sport": sport, "book": 0.0, "ok": False, "second": False}
    mids = [1 / markets_config.mid(q[0], q[1]) for q in quotes]
    target = active / len(backs)
    second = all(abs(p / sum(mids) * back / target - 1) <= markets_config.PP_TOLERANCE
                 for p, back in zip(mids, backs))
    return {"market_id": market_id, "sport": sport, "book": markets_config.book(backs),
            "ok": markets_config.book_ok(backs), "second": second}


def report_checks(checks):
    by_sport = {}
    for row in checks:
        by_sport.setdefault(row["sport"], []).append(row)
        if not row["ok"]:
            print(f"[price-check] {row['market_id']} dropped: back book {row['book']:.3f}", flush=True)
    for sport, rows in sorted(by_sport.items()):
        print(f"[price-check] {sport}: {sum(r['ok'] for r in rows)} of {len(rows)} passed, median book "
              f"{median(r['book'] for r in rows):.3f}; p x price secondary: {sum(r['second'] for r in rows)} "
              f"within {markets_config.PP_TOLERANCE:.0%}", flush=True)


def _price_racing(conn, client, now, ids, checks):
    catalogue = client.call("listMarketCatalogue", {
        "filter": {"marketIds": ids}, "maxResults": len(ids),
        "marketProjection": ["EVENT", "EVENT_TYPE", "MARKET_START_TIME", "RUNNER_DESCRIPTION"]})
    payload = {"catalogue": [m for m in catalogue if m["marketId"] in ids], "books": fetch_books(client, ids)}
    cards = {}
    try:  # a missing racecard never costs the prices
        cards = racecard.fetch(client, ids)
    except Exception as exc:
        print(f"[racecard] RACECARD_FETCH_FAILED ({exc if isinstance(exc, FetchError) else type(exc).__name__})",
              flush=True)
    conditions = forecasts(payload["catalogue"])
    reader = reader_for(payload, cards, conditions)
    agents = prepare_agents(conn, payload, cards, now)
    markets, tickets = parse(payload, now, agents.reader(reader) if agents else reader, cards, agents=agents)
    report_agents(payload, reader, markets)
    report_separation(tickets)
    for t in tickets:
        if t.get("case"):
            print(f"[skeptic] {t['market_id']} {t['checked']}: {t['case']}", flush=True)
    written = store(conn, markets, tickets, now)
    with conn:
        for t in tickets:
            evidence.log_gates(conn, t["market_id"], t.get("checked") or t["selection"],
                               ",".join(t.get("failed") or []), ",".join(t.get("flags") or []),
                               now.strftime(UTC_FORMAT), conditions.get(t["market_id"]))
    store_states(conn, payload)
    sport_of = {m["market_id"]: m["sport"] for m in markets}
    for b in payload["books"]:
        if b["marketId"] not in sport_of or b.get("status") != "OPEN" or b.get("inplay"):
            continue
        live = [r for r in b["runners"] if r.get("status") == "ACTIVE"]
        quotes = [q for q in map(markets_config.quote, live) if q]
        checks.append(check(b["marketId"], sport_of[b["marketId"]], quotes, len(live)))
    failed = [(c["market_id"],) for c in checks if not c["ok"]]
    with conn:  # an earlier pick must not be locked on a market that now fails
        conn.executemany("UPDATE trial_ticket SET gates_failed = 'book' WHERE market_id = ? AND chain_seq IS NULL",
                         failed)
    fired = sum(1 for t in tickets if t["source"] == "FUSION")
    stopped = Counter(gate_name for t in tickets for gate_name in t["failed"])
    only_mode = sum(1 for t in tickets if t["failed"] == ["mode"])
    print(f"[quotes] {'STUB' if hard_gates.stub_allowed() else 'UNCALIBRATED'} reads: "
          f"{fired} FUSION, {len(tickets) - fired} FAVOURITE; stopped by {dict(stopped)}; "
          f"stopped by mode alone {only_mode}", flush=True)
    return written


def record(path, client, now=None):
    """Save real market responses (never the login reply or any header) as a fixture."""
    payload = collect(client, now or datetime.now(timezone.utc))
    payload["books"] = fetch_books(client, [m["marketId"] for m in payload["catalogue"] if _is_au(m)])
    wa = {m["marketId"] for m in payload["catalogue"] if _is_wa(m)}
    payload["catalogue"] = [m for m in payload["catalogue"] if m["marketId"] in wa]
    with open(path, "w") as out:
        json.dump(payload, out, indent=1)
    return len(wa)


def main(argv=()):
    missing = missing_env()
    if missing:
        print(f"RED   quote fetch (missing env: {', '.join(missing)})")
        return 1
    if list(argv[:1]) == ["--record"]:
        try:
            count = record(argv[1], Betfair(*(os.environ[name] for name in ENV)))
        except Exception as exc:
            print(f"RED   record ({type(exc).__name__})")
            return 1
        print(f"PASS  recorded {count} WA markets to {argv[1]}")
        return 0
    try:
        db.init_db()
        conn = db.connect()
        try:
            ok, message = run(conn, Betfair(*(os.environ[name] for name in ENV)))
        finally:
            conn.close()
    except Exception as exc:
        ok, message = False, type(exc).__name__  # messages could echo secrets
    print(f"{'PASS' if ok else 'RED '}  quote fetch ({message})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
