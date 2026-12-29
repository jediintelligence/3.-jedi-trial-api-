"""Bookmaker prices from PuntersEdge, shown beside the board picks.

Display only: nothing here reaches the engine, a ticket or a result. Off until
PUNTERSEDGE_API_KEY is set. The key goes in one request header and is never
logged. A failed call leaves the boards as they were."""
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = "https://api.puntersedge.online"
CREDIT = {"text": "Prices by PuntersEdge", "url": "https://puntersedge.online"}
TTL = 600            # one refresh every ten minutes at most, and only while a board is open
CATALOGUE_TTL = 86400
OLD_SECONDS = 900    # an older quote is not shown
RESERVE = 500        # credits left unspent
# Shown in this order. Additional providers follow alphabetically.
SHOWN = ("Sportsbet", "bet365", "TAB", "TABtouch", "Ladbrokes", "Neds")
NAMES = {"sportsbet": "Sportsbet", "bet365": "bet365", "bet365_au": "bet365", "tab": "TAB",
         "tabtouch": "TABtouch", "ladbrokes": "Ladbrokes", "ladbrokes_au": "Ladbrokes", "neds": "Neds",
         "unibet": "Unibet", "pointsbetau": "PointsBet", "betr": "Betr", "betr_au": "Betr",
         "betright": "BetRight", "palmerbet": "Palmerbet", "playup": "NextBet", "betdeluxe": "BetDeluxe"}
CATEGORY = {"horse": "TB", "harness": "HRN", "greyhound": "GRY"}
# Our sport -> words in the title of PuntersEdge's sport list.
TITLES = {"AFL": ("afl",), "NRL": ("nrl",), "NBA": ("nba",), "WNBL": ("wnbl",), "TENNIS": ("tennis",),
          "CRICKET": ("big bash",), "COMBAT": ("mma", "boxing")}

_cache = {}          # path -> (fetched at, data or None)
_lock = threading.Lock()


def key():
    return os.environ.get("PUNTERSEDGE_API_KEY", "").strip()


def _get(url):
    request = urllib.request.Request(url, headers={"X-API-Key": key(), "Accept": "application/json",
                                                   "User-Agent": "jedi-trial-api"})
    with urllib.request.urlopen(request, timeout=8) as reply:
        return json.load(reply)


def _cached(path, ttl=TTL, **params):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    with _lock:
        held = _cache.get(url)
        if held and time.monotonic() - held[0] < ttl:
            if isinstance(held[1], list):
                elapsed = int(time.monotonic() - held[0])
                return [dict(item, _elapsed=elapsed) for item in held[1]]
            return held[1]
        try:
            data = _get(url)
        except urllib.error.HTTPError as exc:
            data = None
            print(f"[shop] {path} HTTP {exc.code}", flush=True)
        except Exception as exc:  # the type only: a message could carry the request
            data = None
            print(f"[shop] {path} failed ({type(exc).__name__})", flush=True)
        _cache[url] = (time.monotonic(), data)
        return data


def reset():
    _cache.clear()


def _affordable():
    """The usage call is free. Unknown counts as yes: the key's own limit still applies."""
    usage = _cached("/v1/usage")
    if not usage:
        return True
    left = usage.get("credits_remaining")
    print(f"[shop] plan {usage.get('plan')}, credits left {left}", flush=True)
    return left is None or left > RESERVE


def _words(text):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"^\s*\d+\.\s*", "", text or "").lower())


def _when(stamp):
    try:
        found = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


def _near(a, b, minutes):
    a, b = _when(a), _when(b)
    return bool(a and b) and abs(a - b) <= timedelta(minutes=minutes)


def _quote(book, price, entry, parent, books):
    if not book or not isinstance(price, (int, float)) or not math.isfinite(price) or price <= 1:
        return
    age = entry.get("age_seconds")
    updated = _when(entry.get("last_update"))
    if isinstance(age, (int, float)) and math.isfinite(age) and age >= 0:
        age = int(age) + parent.get("_elapsed", 0)
    elif updated:
        age = max(0, int((datetime.now(timezone.utc) - updated).total_seconds()))
    else:
        age = None
    name = NAMES.get(book, book)
    old = bool(entry.get("stale") or (age is not None and age > OLD_SECONDS))
    books[name] = (float(price), age, old)


def _usable(quotes):
    return [price for price, age, old in quotes.values() if not old and age is not None]


def _race_quotes(leg, cards, place=False):
    """{book: (price, age)} for a racing leg, from whichever cards hold its race."""
    found = re.match(r"^(.*?) R(\d+)$", leg["event"] or "")
    if not found:
        return {}
    venue, number, runner, books = _words(found.group(1)), int(found.group(2)), _words(leg["runner"]), {}
    for card in cards:
        for race in card or []:
            if (CATEGORY.get(race.get("category")) != leg["sport"] or race.get("race_number") != number
                    or venue not in (_words(race.get("venue")), _words(race.get("venue_canonical")))
                    or not _near(race.get("start_time"), leg["start_utc"], 20)):
                continue
            for horse in race.get("runners") or []:
                if _words(horse.get("name")) != runner:
                    continue
                for entry in horse.get("bookmakers") or []:
                    _quote(entry.get("key"), entry.get("place_price" if place else "win_price"), entry, race, books)
                best = horse.get("best_place" if place else "best_win") or {}
                if best and NAMES.get(best.get("bookmaker"), best.get("bookmaker")) not in books:
                    _quote(best.get("bookmaker"), best.get("price"), best, race, books)
    return books


def _match_quotes(leg, events):
    """Head-to-head only: a line or total price would not be the same bet."""
    if leg["market_type"] == "LINE" or leg["market"] != "Match Odds":
        return {}
    runner, books = _words(leg["runner"]), {}
    for event in events:
        teams = (_words(event.get("home_team")), _words(event.get("away_team")))
        if runner not in teams or not _near(event.get("commence_time"), leg["start_utc"], 180):
            continue
        if not all(t and t in _words(leg["event"]) for t in teams):
            continue
        for entry in event.get("bookmakers") or []:
            for market in entry.get("markets") or []:
                if market.get("key") != "h2h":
                    continue
                for outcome in market.get("outcomes") or []:
                    if _words(outcome.get("name")) == runner:
                        _quote(entry.get("key"), outcome.get("price"), entry, event, books)
    return books


def _fetch(horizon, legs):
    cards, events = [], {}
    sports = {leg["sport"] for leg in legs}
    if sports & set(CATEGORY.values()):
        if horizon == "today":
            cards.append(_cached("/v1/racing/next-to-go", num_races=200, country="AU",
                                 include_unresolved="true"))
        else:  # next-to-go stops at 24 hours; this one reaches 48 with the highest price only
            cards.append(_cached("/v1/racing/best-odds", hours_ahead=48, num_races=150, country="AU",
                                 include_unresolved="true"))
    wanted = sports & set(TITLES)
    if wanted:
        listed = _cached("/v1/sports", CATALOGUE_TTL) or []
        for sport in sorted(wanted):
            events[sport] = []
            found = [s for s in listed if s.get("active") is not False
                     and any(w in str(s.get("title", "")).lower() for w in TITLES[sport])]
            for one in found[:2]:
                path = "/v1/sports/" + urllib.parse.quote(str(one.get("key")), safe="") + "/odds"
                events[sport] += _cached(path, markets="h2h") or []
    return cards, events


def _show(quotes):
    order = [b for b in SHOWN if b in quotes] + sorted(set(quotes) - set(SHOWN))
    valid = [b for b in order if not quotes[b][2] and quotes[b][1] is not None]
    top = max(valid, key=lambda b: quotes[b][0], default=None)
    return {"books": [[b, *quotes[b]] for b in order],
            "top": [top, quotes[top][0]] if top else None}


BOOK_RANGE = (0.90, 1.60)   # sum of 1/best price: outside this the book is not whole


def _match_runners(row, events):
    """{team: best price} for a match the exchange has not priced yet."""
    best = {}
    for event in events:
        teams = (event.get("home_team"), event.get("away_team"))
        if not all(t and _words(t) in _words(row["event"]) for t in teams):
            continue
        for name in [*teams, "Draw"]:
            quotes = _match_quotes({"market": "Match Odds", "market_type": "MATCH", "runner": name,
                                    "event": row["event"], "start_utc": row["start_utc"]}, [event])
            if prices := _usable(quotes):
                best[name] = max(prices)
    return best


def _race_runners(row, cards):
    """{runner: best price} for a race the exchange has not priced yet."""
    found = re.match(r"^(.*?) R(\d+)$", row["event"] or "")
    if not found or row["market_type"] == "LINE":  # our race win markets are typed MATCH
        return {}
    venue, number = _words(found.group(1)), int(found.group(2))
    names = {}
    for card in cards:
        for race in card or []:
            if (CATEGORY.get(race.get("category")) == row["sport"] and race.get("race_number") == number
                    and venue in (_words(race.get("venue")), _words(race.get("venue_canonical")))
                    and _near(race.get("start_time"), row["start_utc"], 20)):
                for horse in race.get("runners") or []:
                    if horse.get("name"):
                        names.setdefault(_words(horse["name"]), horse["name"])
    best = {}
    for name in names.values():
        quotes = _race_quotes({**row, "runner": name}, cards)
        if prices := _usable(quotes):
            best[name] = max(prices)
    return best


def _miss_reason(row, cards, prices):
    """Aggregate diagnostics only. Never broaden a match or log the field."""
    if len(prices) >= 2:
        return "book_range"
    if prices:
        return "one_usable_runner"
    match = re.match(r"^(.+) R(\d+)$", row["event"] or "")
    if not match or row["market_type"] == "LINE":
        return "missing_race_identity_or_line"
    if not any(cards):
        return "empty_feed"
    venue, number = _words(match[1]), int(match[2])
    candidates = [r for card in cards for r in (card or []) if CATEGORY.get(r.get("category")) == row["sport"]
                  and venue in (_words(r.get("venue")), _words(r.get("venue_canonical")))]
    if not candidates:
        return "venue_or_code_absent"
    same = [r for r in candidates if r.get("race_number") == number]
    if not same:
        return "race_number_absent"
    if not any(_near(r.get("start_time"), row["start_utc"], 20) for r in same):
        return "start_mismatch"
    return "no_usable_quotes"


def favourites(open_rows, horizon):
    """{market_id: {runner: highest bookmaker price}} for rows with no exchange price.
    Display only: never stored, never an input to the engine, a ticket or a result."""
    if not key() or horizon not in ("today", "48h") or not open_rows or not _affordable():
        return {}
    cards, events = _fetch(horizon, open_rows)
    out = {}
    misses = {}
    for row in open_rows:
        prices = (_race_runners(row, cards) if row["sport"] in CATEGORY.values()
                  else _match_runners(row, events.get(row["sport"], [])))
        if len(prices) >= 2 and BOOK_RANGE[0] <= sum(1 / v for v in prices.values()) <= BOOK_RANGE[1]:
            out[row["market_id"]] = prices
        elif row["sport"] in CATEGORY.values():
            reason = _miss_reason(row, cards, prices)
            misses[reason] = misses.get(reason, 0) + 1
    if misses:
        print(f"[shop] unmatched races {horizon}: {misses}", flush=True)
    print(f"[shop] bookmaker prices found for {len(out)} of {len(open_rows)} unpriced markets", flush=True)
    return out


def attach(built, horizon):
    """Add `shop` to every priced single and multi on the board. Returns the credit
    line when any price is shown, else None."""
    if not key() or horizon not in ("today", "48h"):
        return None
    rows = built["singles"] + built["multis"] + built["best"]
    legs = [leg for row in rows for leg in row.get("legs", [row]) if leg.get("runner")]
    if not legs or not _affordable():
        return None
    cards, events = _fetch(horizon, legs)
    shown = False
    for row in rows:
        parts = row.get("legs", [row])
        if not all(leg.get("runner") for leg in parts):
            continue
        each = [_race_quotes(leg, cards) if leg["sport"] in CATEGORY.values()
                else _match_quotes(leg, events.get(leg["sport"], [])) for leg in parts]
        if len(parts) == 1 and parts[0]["sport"] in CATEGORY.values():
            places = _race_quotes(parts[0], cards, place=True)
            if places:
                row["shop_place"] = _show(places)
                shown = True
        both = set(each[0]).intersection(*each[1:])  # a multi is one book's ticket
        if not both:
            continue
        quotes = {}
        for name in both:
            price = 1.0
            for leg in each:
                price *= leg[name][0]
            ages = [leg[name][1] for leg in each]
            quotes[name] = (round(price, 2), None if None in ages else max(ages),
                            any(leg[name][2] for leg in each))
        row["shop"] = _show(quotes)
        shown = True
    return dict(CREDIT) if shown else None
