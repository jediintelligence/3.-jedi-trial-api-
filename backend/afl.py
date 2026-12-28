"""AFL team ratings from Squiggle's fixtures and scores. Local arithmetic only:
no price goes in and nothing here is ever sent to an AI."""
import json
import math
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from backend import store

URL = "https://api.squiggle.com.au/?"
FIRST_SEASON = 2022          # warms the ratings up and is not scored
AGAIN_AFTER = 24 * 3600      # a season still being played is asked for once a day
# Fixed before any result was looked at, so the scores below are not fitted to them.
START, HOME, STEP, CARRY = 1500.0, 35.0, 40.0, 0.75


def contact():
    """Squiggle requires a real contact address. Without one nothing is fetched."""
    return os.getenv("SQUIGGLE_CONTACT_EMAIL", "").strip()


def download(year):
    request = urllib.request.Request(URL + urllib.parse.urlencode({"q": "games", "year": year}),
                                     headers={"User-Agent": f"Bet Truth AFL Research - {contact()}"})
    with urllib.request.urlopen(request, timeout=10) as reply:
        return json.load(reply)["games"]


def refresh(conn, now=None):
    """At most one request per call. A finished season is never asked for again."""
    now = now or datetime.now(timezone.utc)
    if not contact():
        return None
    for year in range(FIRST_SEASON, now.year + 2):
        last = conn.execute("SELECT at_epoch FROM afl_fetch WHERE year = ?", (year,)).fetchone()
        if last:
            games, unfinished = conn.execute(
                "SELECT COUNT(*), SUM(CASE WHEN complete < 100 THEN 1 ELSE 0 END) FROM afl_game WHERE year = ?",
                (year,)).fetchone()
            if (year < now.year and games and not unfinished) or now.timestamp() - last[0] < AGAIN_AFTER:
                continue
        # Marked first, so a refusal is not repeated every minute.
        with conn:
            conn.execute("DELETE FROM afl_fetch WHERE year = ?", (year,))
            conn.execute("INSERT INTO afl_fetch (year, at_epoch) VALUES (?,?)", (year, now.timestamp()))
        found = [(g["id"], year, g.get("round"), g["unixtime"], g["hteam"], g["ateam"], g.get("hscore"),
                  g.get("ascore"), g.get("complete") or 0)
                 for g in download(year) if g.get("hteam") and g.get("ateam") and g.get("unixtime")]
        with conn:
            for row in found:
                conn.execute("DELETE FROM afl_game WHERE game_id = ?", (row[0],))
                conn.execute("INSERT INTO afl_game (game_id, year, round, start_epoch, home, away, home_score, "
                             "away_score, complete) VALUES (?,?,?,?,?,?,?,?,?)", row)
        return year, len(found)
    return None


def chance(home, away):
    """The home team's chance, ratings and home ground only."""
    return 1 / (1 + 10 ** ((away - home - HOME) / 400))


def rate(games):
    """Walk the games in order, scoring each forecast before its result is used."""
    ratings, season, scored = {}, None, []
    for year, home, away, home_score, away_score, complete in games:
        if complete < 100 or home_score is None or away_score is None:
            continue
        if year != season:
            ratings = {t: START + (r - START) * CARRY for t, r in ratings.items()}
            season = year
        h, a = ratings.get(home, START), ratings.get(away, START)
        p = chance(h, a)
        result = 1.0 if home_score > away_score else 0.0 if home_score < away_score else 0.5
        if year > FIRST_SEASON:
            scored.append((p, result))
        move = STEP * math.log(abs(home_score - away_score) + 1) / math.log(31) * (result - p)
        if result == 0.5:
            move = STEP * (result - p)
        ratings[home], ratings[away] = h + move, a - move
    return ratings, scored


def report(conn, now=None):
    now = now or datetime.now(timezone.utc)
    ratings, scored = rate(conn.execute(
        "SELECT year, home, away, home_score, away_score, complete FROM afl_game ORDER BY start_epoch, game_id"
    ).fetchall())
    n = len(scored)
    decided = [(p, r) for p, r in scored if r != 0.5]
    coming = conn.execute("SELECT home, away, start_epoch FROM afl_game WHERE complete = 0 AND start_epoch > ? "
                          "ORDER BY start_epoch LIMIT 9", (now.timestamp(),)).fetchall()
    return {
        "on": bool(contact()), "games": n,
        "picked": round(100 * sum((p > 0.5) == (r == 1) for p, r in decided) / len(decided), 1) if decided else None,
        "home_won": round(100 * sum(r == 1 for _, r in decided) / len(decided), 1) if decided else None,
        "log_loss": round(-sum(r * math.log(p) + (1 - r) * math.log(1 - p) for p, r in scored) / n, 3) if n else None,
        "brier": round(sum((p - r) ** 2 for p, r in scored) / n, 3) if n else None,
        "teams": [[team, round(r)] for team, r in sorted(ratings.items(), key=lambda x: -x[1])],
        "coming": [{"home": h, "away": a, "at": start,
                    "home_chance": round(100 * chance(ratings.get(h, START), ratings.get(a, START)))}
                   for h, a, start in coming],
    }
