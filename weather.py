"""Forecast rain and wind for a WA venue, from MET Norway (no key).

Locationforecast 2.0, CC BY 4.0, commercial use allowed with credit. They ask for
a User-Agent that says who is calling. It gives forecasts only, so rain that has
already fallen is known only from hours kept from earlier calls: with less than a
full day of them, a dry total means "unknown", not "good". The track condition is
an ESTIMATE from rainfall, not the official track rating. A failed request means
no weather read; nothing else depends on it.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
AGENT = "JEDISports/1.0 github.com/jediintelligence/3.-jedi-trial-api-"
# Approximate latitude and longitude of each track or its town.
VENUES = {"ascot": (-31.92, 115.93), "belmont": (-31.95, 115.91), "pinjarra": (-32.63, 115.87),
          "bunbury": (-33.35, 115.66), "northam": (-31.66, 116.67), "york": (-31.89, 116.77),
          "geraldton": (-28.79, 114.63), "kalgoorlie": (-30.76, 121.47), "albany": (-34.99, 117.86),
          "narrogin": (-32.94, 117.18), "gloucester park": (-31.96, 115.88),
          "cannington": (-32.02, 115.94), "mandurah": (-32.54, 115.75)}
SOFT_MM, HEAVY_MM = 2.0, 10.0  # UNFITTED: rain in the 24 hours before the start
WINDY_KMH = 25.0               # UNFITTED
REFRESH = 3 * 3600             # they ask callers outside the Nordics not to repeat sooner
KEEP = 48                      # hours of earlier forecast kept per venue
BACKOFF_FIRST, BACKOFF_MAX = 30 * 60, 6 * 3600  # seconds, doubling after each refusal
STAMP = "%Y-%m-%dT%H:00:00Z"
_received = {}
_cache = {}    # venue -> (fetched at, {hour: (rain mm or None, wind km/h or None)})
_backoff = {"until": 0.0, "wait": 0}


class Backoff(Exception):
    """Refused earlier; not calling again yet."""


def reset():
    _cache.clear()
    _received.clear()
    _backoff.update(until=0.0, wait=0)


def _get(url):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=10) as reply:
        return json.loads(reply.read())


def _hours(reply):
    out = {}
    for step in reply["properties"]["timeseries"]:
        data = step["data"]
        rain = data.get("next_1_hours", {}).get("details", {}).get("precipitation_amount")
        wind = data.get("instant", {}).get("details", {}).get("wind_speed")  # metres a second
        out[step["time"]] = (rain, None if wind is None else round(wind * 3.6, 1))
    return out


def _forecast(venue, http):
    at, hours = _cache.get(venue, (0.0, {}))
    if time.time() - at < REFRESH:
        return hours
    if time.time() < _backoff["until"]:
        raise Backoff()
    lat, lon = VENUES[venue]
    url = f"{URL}?{urllib.parse.urlencode({'lat': lat, 'lon': lon})}"
    try:
        fresh = _hours(http(url))
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):  # the refusal is on us, so it covers every venue
            _backoff["wait"] = min(BACKOFF_MAX, _backoff["wait"] * 2 or BACKOFF_FIRST)
            _backoff["until"] = time.time() + _backoff["wait"]
        raise
    _backoff["wait"] = 0
    if fresh:
        first = min(fresh)
        earlier = sorted(h for h in hours if h < first)[-KEEP:]
        hours = {**{h: hours[h] for h in earlier}, **fresh}
        _cache[venue] = (time.time(), hours)
        _received[venue] = (int(time.time()), url)
    return hours


def conditions(venue, start, http=None):
    """{"rain_mm", "wind_kmh", "track", "wet", "windy"} at the start, or None.
    A refused call is None, and nothing is asked again until the backoff ends."""
    venue = str(venue or "").lower()
    if venue not in VENUES:
        return None
    try:
        hours = _forecast(venue, http or _get)
    except Backoff:
        return None  # still refused: a neutral no-read, not a failure
    except urllib.error.HTTPError as exc:
        if exc.code not in (403, 429):
            raise
        print(f"[weather] no read venue={venue}: refused, next call in "
              f"{_backoff['wait'] // 60} min or later", flush=True)
        return None
    wind = hours.get(start.strftime(STAMP), (None, None))[1]
    if wind is None:
        return None
    before = [hours.get((start - timedelta(hours=h)).strftime(STAMP), (None, None))[0] for h in range(24)]
    known = [v for v in before if v is not None]
    rain = sum(known)
    track = ("HEAVY" if rain > HEAVY_MM else "SOFT" if rain >= SOFT_MM else
             "GOOD" if len(known) == 24 else "UNKNOWN")
    return {"rain_mm": round(rain, 1), "wind_kmh": wind, "track": track,
            "wet": rain >= SOFT_MM, "windy": wind >= WINDY_KMH}


def sources():
    day = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 8 * 3600))  # Perth
    return [{"venue": v, "day": day, "received": t, "url": url} for v, (t, url) in _received.copy().items()]
