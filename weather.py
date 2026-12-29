"""Forecast rain and wind for a WA venue, from Open-Meteo (no key).

The free service is for non-commercial use only (CC BY 4.0). The track condition
here is an ESTIMATE from rainfall, not the official track rating. A failed
request means no weather read; nothing else depends on it.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

URL = "https://api.open-meteo.com/v1/forecast"
# Approximate latitude and longitude of each track or its town.
VENUES = {"ascot": (-31.92, 115.93), "belmont": (-31.95, 115.91), "pinjarra": (-32.63, 115.87),
          "bunbury": (-33.35, 115.66), "northam": (-31.66, 116.67), "york": (-31.89, 116.77),
          "geraldton": (-28.79, 114.63), "kalgoorlie": (-30.76, 121.47), "albany": (-34.99, 117.86),
          "narrogin": (-32.94, 117.18), "gloucester park": (-31.96, 115.88),
          "cannington": (-32.02, 115.94), "mandurah": (-32.54, 115.75)}
SOFT_MM, HEAVY_MM = 2.0, 10.0  # UNFITTED: rain in the 24 hours before the start
WINDY_KMH = 25.0               # UNFITTED
BACKOFF_FIRST, BACKOFF_MAX = 30 * 60, 6 * 3600  # seconds, doubling after each 429
_received = {}
_cache = {}    # (venue, meeting date in Perth) -> hourly forecast: one call a meeting
_backoff = {"until": 0.0, "wait": 0}


class Backoff(Exception):
    """Refused with 429 earlier; not calling again yet."""


def reset():
    _cache.clear()
    _received.clear()
    _backoff.update(until=0.0, wait=0)


def _get(url):
    with urllib.request.urlopen(url, timeout=10) as reply:
        return json.loads(reply.read())


def _forecast(venue, day, http):
    if (venue, day) not in _cache:
        if time.time() < _backoff["until"]:
            raise Backoff()
        lat, lon = VENUES[venue]
        query = urllib.parse.urlencode({
            "latitude": lat, "longitude": lon, "hourly": "precipitation,wind_speed_10m",
            "past_days": 1, "forecast_days": 3, "timezone": "UTC", "wind_speed_unit": "kmh"})
        try:
            _cache[(venue, day)] = http(f"{URL}?{query}")["hourly"]
            _received[(venue, day)] = (int(time.time()), f"{URL}?{query}")
        except urllib.error.HTTPError as exc:
            if exc.code == 429:  # the limit is on our address, so it covers every venue
                _backoff["wait"] = min(BACKOFF_MAX, _backoff["wait"] * 2 or BACKOFF_FIRST)
                _backoff["until"] = time.time() + _backoff["wait"]
            raise
        _backoff["wait"] = 0
    return _cache[(venue, day)]


def conditions(venue, start, http=None):
    """{"rain_mm", "wind_kmh", "track", "wet", "windy"} at the start, or None.
    A refused (429) call is None, and nothing is asked again until the backoff ends."""
    venue = str(venue or "").lower()
    if venue not in VENUES:
        return None
    day = (start + timedelta(hours=8)).date()  # Perth
    try:
        hourly = _forecast(venue, day, http or _get)
    except Backoff:
        return None  # still refused: a neutral no-read, not a failure
    except urllib.error.HTTPError as exc:
        if exc.code != 429:
            raise
        print(f"[weather] no read venue={venue}: refused, next call in "
              f"{_backoff['wait'] // 60} min or later", flush=True)
        return None
    stamp = "%Y-%m-%dT%H:00"
    at = hourly["time"].index(start.strftime(stamp))
    first = hourly["time"].index((start - timedelta(hours=23)).strftime(stamp))
    rain = sum(v or 0 for v in hourly["precipitation"][first:at + 1])
    wind = hourly["wind_speed_10m"][at]
    if wind is None:
        return None
    track = "HEAVY" if rain > HEAVY_MM else "SOFT" if rain >= SOFT_MM else "GOOD"
    return {"rain_mm": round(rain, 1), "wind_kmh": wind, "track": track,
            "wet": rain >= SOFT_MM, "windy": wind >= WINDY_KMH}


def sources():
    return [{"venue": v, "day": str(day), "received": t, "url": url}
            for (v, day), (t, url) in _received.copy().items()]
