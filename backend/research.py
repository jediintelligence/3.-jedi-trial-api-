"""Only structured public feeds already fetched locally. Never submit market text."""
import weather
from backend import afl


def sources(conn):
    items = []
    for year, at in conn.execute("SELECT year,received_epoch FROM afl_source ORDER BY year DESC").fetchall():
        final = conn.execute("SELECT home,home_score,away_score,away FROM afl_game WHERE year=? AND "
                             "complete=100 AND start_epoch<? AND home_score IS NOT NULL AND away_score IS NOT NULL "
                             "ORDER BY start_epoch DESC LIMIT 1", (year, at)).fetchone()
        items.append({"title": f"Squiggle AFL {year}", "received": at, "url": f"{afl.URL}q=games&year={year}",
                      "summary": "{} {} – {} {}".format(*final) if final else "No final scores yet."})
    return items + [{**s, "title": f"Open-Meteo • {s['venue']} • {s['day']}"} for s in weather.sources()]


def read(conn, market_id):
    row = conn.execute("SELECT sport,venue FROM market WHERE market_id=?", (market_id,)).fetchone()
    if row and row[0] == "AFL":
        games = conn.execute("SELECT home,away,home_score,away_score,start_epoch,g.year,s.received_epoch "
                             "FROM afl_game g JOIN afl_source s ON s.year=g.year WHERE complete=100 "
                             "AND start_epoch<s.received_epoch ORDER BY start_epoch DESC LIMIT 10").fetchall()
        return {"available": bool(games), "finals": [
            {"home": h, "away": a, "score": [x,y], "start": t, "received": at, "source": f"{afl.URL}q=games&year={yr}"}
            for h,a,x,y,t,yr,at in games]}
    if row and row[0] in ("HRN", "TB", "GRY"):
        from backend.plugins.registry import _weather
        result = _weather(conn, market_id)
        result["sources"] = [s for s in weather.sources() if s["venue"] == str(row[1]).lower()]
        return result
    return {"available": False}
