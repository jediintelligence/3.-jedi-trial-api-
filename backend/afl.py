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
            if found:
                conn.execute("DELETE FROM afl_source WHERE year=?", (year,))
                conn.execute("INSERT INTO afl_source VALUES (?,?)", (year, int(now.timestamp())))
                freeze(conn, int(now.timestamp()))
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


def freeze(conn, at):
    """Freeze once within 48 hours. Only the successfully refreshed fixtures qualify."""
    games = conn.execute("SELECT year, home, away, home_score, away_score, complete FROM afl_game "
                         "WHERE start_epoch < ? AND complete=100 AND home_score IS NOT NULL "
                         "AND away_score IS NOT NULL ORDER BY start_epoch, game_id", (at,)).fetchall()
    ratings, _ = rate(games)
    if not games:
        return
    for gid, year, h, a, start in conn.execute(
            "SELECT game_id,g.year,home,away,start_epoch FROM afl_game g JOIN afl_source s ON s.year=g.year "
            "WHERE complete=0 AND start_epoch>? AND start_epoch<=? AND received_epoch=?",
            (at, at + 172800, at)).fetchall():
        if h not in ratings or a not in ratings or games[-1][0] < year - 1:
            continue
        carry = CARRY if year > games[-1][0] else 1
        p = chance(START + carry*(ratings[h]-START), START + carry*(ratings[a]-START))
        conn.execute("INSERT OR IGNORE INTO afl_forecast VALUES (?,?,?,?,?,?,1)", (gid,h,a,start,at,p))


def live(conn, at):
    rows = conn.execute("SELECT f.probability,g.home_score,g.away_score FROM afl_forecast f JOIN afl_game g "
                        "ON g.game_id=f.game_id AND g.home=f.home AND g.away=f.away AND g.start_epoch=f.start_epoch "
                        "WHERE g.complete=100 AND g.start_epoch<? AND g.home_score IS NOT NULL "
                        "AND g.away_score IS NOT NULL", (at,)).fetchall()
    pairs = [(p, .5 if h == a else float(h > a)) for p,h,a in rows]
    n = len(pairs)
    return {"n": n, "brier": round(sum((p-y)**2 for p,y in pairs)/n, 4) if n else None,
            "loss": round(-sum(y*math.log(p)+(1-y)*math.log1p(-p) for p,y in pairs)/n, 4) if n else None}


def report(conn, now=None):
    now = now or datetime.now(timezone.utc)
    ratings, scored = rate(conn.execute(
        "SELECT year, home, away, home_score, away_score, complete FROM afl_game WHERE start_epoch<? ORDER BY start_epoch, game_id", (now.timestamp(),)
    ).fetchall())
    n = len(scored)
    decided = [(p, r) for p, r in scored if r != 0.5]
    coming = conn.execute("SELECT g.home, g.away, g.start_epoch,f.probability,f.made_epoch FROM afl_game g LEFT JOIN afl_forecast f ON f.game_id=g.game_id AND f.start_epoch=g.start_epoch AND f.home=g.home AND f.away=g.away WHERE complete = 0 AND g.start_epoch > ? "
                          "ORDER BY g.start_epoch LIMIT 9", (now.timestamp(),)).fetchall()
    return {
        "live": live(conn, now.timestamp()), "on": bool(contact()), "games": n,
        "picked": round(100 * sum((p > 0.5) == (r == 1) for p, r in decided) / len(decided), 1) if decided else None,
        "home_won": round(100 * sum(r == 1 for _, r in decided) / len(decided), 1) if decided else None,
        "log_loss": round(-sum(r * math.log(p) + (1 - r) * math.log(1 - p) for p, r in scored) / n, 3) if n else None,
        "brier": round(sum((p - r) ** 2 for p, r in scored) / n, 3) if n else None,
        "teams": [[team, round(r)] for team, r in sorted(ratings.items(), key=lambda x: -x[1])],
        "coming": [{"home": h, "away": a, "at": start,
                    "made": made, "pick": (h if p > .5 else a) if p and p != .5 else None,
                    "home_chance": round(100 * (p or chance(ratings.get(h, START), ratings.get(a, START))))}
                   for h, a, start, p, made in coming],
    }


def matched(conn, start, names):
    """Only an exact two-team, same-start match can use a frozen pick."""
    if not start or len(names) != 2:
        return None
    epoch = datetime.fromisoformat(start.replace("Z", "+00:00")).timestamp()
    rows = conn.execute("SELECT f.home,f.away,f.probability FROM afl_forecast f JOIN afl_game g "
                        "ON f.game_id=g.game_id AND f.home=g.home AND f.away=g.away AND f.start_epoch=g.start_epoch "
                        "WHERE f.start_epoch=? AND g.complete=0", (epoch,)).fetchall()
    matches = [{h: p, a: 1-p} for h,a,p in rows if {h,a} == set(names)]
    return matches[0] if len(matches) == 1 else None
