from datetime import datetime, timedelta, timezone

import pytest

from backend import shop_prices as shop

START = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")


def leg(runner="1. Fast One", sport="TB", event="Gosford R8", market="R8 1000m", market_type="MATCH"):
    return {"runner": runner, "sport": sport, "event": event, "market": market,
            "market_type": market_type, "start_utc": START}


def book(name, price, **extra):
    return {"key": name, "win_price": price, "age_seconds": 30, "stale": False, **extra}


def card(number, *books, name="Fast One"):
    return {"category": "horse", "venue": "Gosford", "race_number": number, "start_time": START,
            "runners": [{"name": name, "bookmakers": list(books)}]}


@pytest.fixture
def feed(monkeypatch):
    calls = []
    replies = {"/v1/usage": {"credits_remaining": 100000}}

    def get(url):
        calls.append(url)
        return replies[url.split(shop.BASE)[1].split("?")[0]]

    shop.reset()
    monkeypatch.setenv("PUNTERSEDGE_API_KEY", "test")
    monkeypatch.setattr(shop, "_get", get)
    yield replies, calls
    shop.reset()


def test_no_key_means_no_calls(monkeypatch):
    monkeypatch.delenv("PUNTERSEDGE_API_KEY", raising=False)
    monkeypatch.setattr(shop, "_get", lambda url: pytest.fail("called"))
    assert shop.attach({"singles": [leg()], "multis": [], "best": []}, "today") is None


def test_single_shows_all_but_excludes_old_from_highest(feed):
    feed[0]["/v1/racing/next-to-go"] = [card(8, book("sportsbet", 3.2), book("bet365", 3.4),
                                             book("unibet", 3.6), book("tab", 9.0, stale=True),
                                             book("neds", 9.0, age_seconds=5000))]
    row = leg()
    assert shop.attach({"singles": [row], "multis": [], "best": []}, "today")["text"] == "Prices by PuntersEdge"
    assert row["shop"]["books"] == [["Sportsbet", 3.2, 30, False], ["bet365", 3.4, 30, False],
        ["TAB", 9.0, 30, True], ["Neds", 9.0, 5000, True], ["Unibet", 3.6, 30, False]]
    assert row["shop"]["top"] == ["Unibet", 3.6]


def test_other_race_or_runner_gets_nothing(feed):
    feed[0]["/v1/racing/next-to-go"] = [card(7, book("tab", 3.0)), card(8, book("tab", 3.0), name="Other")]
    row = leg()
    assert shop.attach({"singles": [row], "multis": [], "best": []}, "today") is None
    assert "shop" not in row


def test_multi_is_priced_at_one_book(feed):
    feed[0]["/v1/racing/next-to-go"] = [card(8, book("tab", 2.0), book("neds", 3.0)),
                                        card(9, book("tab", 2.5))]
    row = {"legs": [leg(), leg(event="Gosford R9")]}
    shop.attach({"singles": [], "multis": [row], "best": []}, "today")
    assert row["shop"]["books"] == [["TAB", 5.0, 30, False]]


def test_match_odds_and_cache(feed):
    replies, calls = feed
    replies["/v1/sports"] = [{"key": "nrl", "title": "NRL", "active": True}]
    replies["/v1/sports/nrl/odds"] = [{
        "home_team": "Sharks", "away_team": "Cowboys", "commence_time": START,
        "bookmakers": [{"key": "sportsbet", "age_seconds": 10, "markets": [
            {"key": "h2h", "outcomes": [{"name": "Sharks", "price": 1.9}]}]}]}]
    for _ in range(2):
        row = leg("Sharks", "NRL", "Sharks v Cowboys", "Match Odds", "MATCH_ODDS")
        line = leg("Sharks -7.5", "NRL", "Sharks v Cowboys", "Handicap", "LINE")
        shop.attach({"singles": [row, line], "multis": [], "best": []}, "today")
        assert row["shop"]["top"] == ["Sportsbet", 1.9] and "shop" not in line
    assert len(calls) == 3


def test_stops_when_credits_run_low_and_survives_failure(feed, capsys):
    feed[0]["/v1/usage"] = {"credits_remaining": 10}
    assert shop.attach({"singles": [leg()], "multis": [], "best": []}, "today") is None
    assert len(feed[1]) == 1
    shop.reset()
    feed[0]["/v1/usage"] = {"credits_remaining": 100000}
    assert shop.attach({"singles": [leg()], "multis": [], "best": []}, "today") is None
    assert "test" not in capsys.readouterr().out


def test_48_hours_uses_best_price(feed):
    feed[0]["/v1/racing/best-odds"] = [{"category": "horse", "venue": "Gosford", "race_number": 8,
        "start_time": START, "runners": [{"name": "Fast One", "best_win": {"bookmaker": "betright", "price": 6.5,
                                                                          "age_seconds": 6, "stale": False}}]}]
    row = leg()
    shop.attach({"singles": [row], "multis": [], "best": []}, "48h")
    assert row["shop"] == {"books": [["BetRight", 6.5, 6, False]], "top": ["BetRight", 6.5]}


def test_unpriced_race_takes_bookmaker_prices(feed):
    feed[0]["/v1/racing/next-to-go"] = [{**card(8, book("tab", 1.8)), "runners": [
        {"name": "Fast One", "bookmakers": [book("tab", 1.8), book("neds", 1.9)]},
        {"name": "Slow Two", "bookmakers": [book("tab", 2.0)]}]}]
    waiting = {"market_id": "m1", "sport": "TB", "event": "Gosford R8", "market": "R8 1000m",
               "market_type": "MATCH", "start_utc": START}
    assert shop.favourites([waiting], "today") == {"m1": {"Fast One": 1.9, "Slow Two": 2.0}}


def test_half_a_field_is_not_a_book(feed):
    feed[0]["/v1/racing/next-to-go"] = [card(8, book("tab", 8.0))]
    waiting = {"market_id": "m1", "sport": "TB", "event": "Gosford R8", "market": "R8 1000m",
               "market_type": "MATCH", "start_utc": START}
    assert shop.favourites([waiting], "today") == {}


def test_unlabelled_australian_races_are_asked_for(feed):
    replies, calls = feed
    replies["/v1/racing/next-to-go"] = []
    shop.attach({"singles": [leg()], "multis": [], "best": []}, "today")
    assert any("include_unresolved=true" in url and "country=AU" in url for url in calls)


def test_place_market_never_competes_with_win(feed):
    feed[0]["/v1/racing/next-to-go"] = [card(8, book("tab", 3.0, place_price=1.4),
                                            book("other", None, place_price=1.8, age_seconds=None))]
    row = leg()
    shop.attach({"singles": [row], "multis": [], "best": []}, "today")
    assert row["shop_place"]["books"] == [["TAB", 1.4, 30, False], ["other", 1.8, None, False]]
    assert row["shop"]["top"] == ["TAB", 3.0]


def test_misses_do_not_log_race_details(feed, capsys):
    feed[0]["/v1/racing/next-to-go"] = [card(8, book("tab", 3, stale=True))]
    rows = [dict(leg(event=event, market_type="MATCH"), market_id=str(i))
            for i, event in enumerate(("Gosford R8", "Gosford R7", "Other R5"))]
    assert shop.favourites(rows, "today") == {}
    log = capsys.readouterr().out
    assert all(k in log for k in ("no_usable_quotes", "race_number_absent", "venue_or_code_absent"))
    assert "Gosford" not in log
