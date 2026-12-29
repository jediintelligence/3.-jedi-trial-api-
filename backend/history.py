"""What our own records held about each runner before a race started.
Point in time: nothing recorded at or after the start is read. No price goes in."""
import re
from datetime import datetime

PRIOR_STARTS = 5  # a small record is pulled toward an even field


def plain(name):
    return re.sub(r"^\s*\d+\.\s*", "", name or "").strip().lower()


def _metres(market_name):
    found = re.search(r"(\d{3,4})\s*m\b", market_name or "")
    return found.group(1) if found else None


def _when(stamp):
    return datetime.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S")


def features(conn, market_id):
    """{runner name: what was known before the start}."""
    race = conn.execute("SELECT sport, event_start_utc, venue, market_name FROM market WHERE market_id = ?",
                        (market_id,)).fetchone()
    if not race or not race[1]:
        return {}
    sport, start, venue, metres = race[0], race[1], race[2], _metres(race[3])
    field = conn.execute("SELECT name, jockey FROM runner WHERE market_id = ?", (market_id,)).fetchall()
    past = conn.execute(
        "SELECT r.name, r.jockey, m.venue, m.market_name, m.event_start_utc, r.market_id "
        "FROM runner r JOIN market m ON m.market_id = r.market_id "
        "WHERE m.sport = ? AND m.event_start_utc < ?", (sport, start)).fetchall()
    # The exchange writes "4. Name" and the racecard writes "Name", so match without the number.
    results = {(r[0], plain(r[1])): (r[2], r[3]) for r in conn.execute(
        "SELECT x.market_id, x.runner, x.status, x.recorded_at_utc FROM race_result x "
        "JOIN market m ON m.market_id = x.market_id WHERE m.sport = ? AND m.event_start_utc < ?",
        (sport, start)).fetchall()}
    past = [tuple(p[:5]) + results.get((p[5], plain(p[0])), (None, None)) for p in past]
    out = {}
    for name, jockey in field:
        mine = [p for p in past if plain(p[0]) == plain(name) and p[5] != "REMOVED"]
        known = [p for p in mine if p[5] and p[6] < start]  # results in hand before the start
        here = [p for p in known if metres and p[2] == venue and _metres(p[3]) == metres]
        rides = [p for p in past if jockey and p[1] == jockey and p[5] in ("WINNER", "LOSER") and p[6] < start]
        won = sum(p[5] == "WINNER" for p in here)
        out[name] = {
            "days_since": (_when(start) - _when(max(p[4] for p in mine))).days if mine else None,
            "starts": len(known), "wins": sum(p[5] == "WINNER" for p in known),
            "here_starts": len(here), "here_wins": won,
            "here_chance": round(100 * (won + PRIOR_STARTS / len(field)) / (len(here) + PRIOR_STARTS)) if here else None,
            "jockey_rides": len(rides), "jockey_wins": sum(p[5] == "WINNER" for p in rides),
        }
    return out
