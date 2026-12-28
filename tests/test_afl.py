from datetime import datetime, timezone

import db
from backend import afl, store

NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)


def game(number, year, when, home_score, away_score, complete=100):
    return {"id": number, "year": year, "round": 1, "unixtime": when, "hteam": "Eagles", "ateam": "Dockers",
            "hscore": home_score, "ascore": away_score, "complete": complete}


def fetch_all(monkeypatch, asked):
    monkeypatch.setenv("SQUIGGLE_CONTACT_EMAIL", "owner@example.com")
    seasons = {2022: [game(1, 2022, 10, 100, 50)], 2023: [game(2, 2023, 20, 90, 60)],
               2027: [game(3, 2027, 2_000_000_000, 0, 0, 0)]}
    monkeypatch.setattr(afl, "download", lambda year: asked.append(year) or seasons.get(year, []))
    db.init_db()
    store.run(lambda c: (c.execute("DELETE FROM afl_game"), c.execute("DELETE FROM afl_fetch")))
    conn = db.connect()
    try:
        while afl.refresh(conn, NOW):
            pass
    finally:
        conn.close()


def test_nothing_is_asked_without_a_contact_address():
    db.init_db()
    assert store.run(lambda c: afl.refresh(c, NOW)) is None


def test_each_season_is_asked_once_and_ratings_follow_results(monkeypatch):
    asked = []
    fetch_all(monkeypatch, asked)
    assert asked == [2022, 2023, 2024, 2025, 2026, 2027]
    found = store.run(lambda c: afl.report(c, NOW))
    assert found["games"] == 1 and found["teams"][0][0] == "Eagles"  # 2022 only warms up
    assert found["coming"][0]["home_chance"] > 50


def test_a_forecast_never_sees_its_own_result():
    _, scored = afl.rate([(2023, "Eagles", "Dockers", 10, 200, 100)])
    assert scored == [(afl.chance(afl.START, afl.START), 0.0)]
