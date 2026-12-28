"""Other sports, boards, futures, drift and timeouts."""
import time
from datetime import datetime, timedelta, timezone

import pytest

import agent_read
import auth
import db
import engine
import fetcher
import fusion
from app import app
from backend import boards, markets, signals, sports, store

NOW = datetime.now(timezone.utc).replace(microsecond=0)


def iso(hours):
    return (NOW + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture(autouse=True)
def own_database(monkeypatch, tmp_path):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "p.sqlite"))
    db.init_db()
    sports.reset()


def market(market_id, event, competition, prices, code="MATCH_ODDS", hours=3, betting="ODDS"):
    listed = {"marketId": market_id, "marketName": "Match Odds", "marketStartTime": iso(hours),
              "competition": {"name": competition}, "event": {"name": event},
              "description": {"marketType": code, "bettingType": betting},
              "runners": [{"selectionId": i, "runnerName": n} for i, n in enumerate(prices, 1)]}
    book = {"marketId": market_id, "status": "OPEN", "inplay": False, "runners": [
        {"selectionId": i, "status": "ACTIVE", "ex": {"availableToBack": [{"price": p}]}}
        for i, p in enumerate(prices.values(), 1)]}
    return listed, book


TYPES = {"Australian Rules": "a", "Rugby League": "b", "Basketball": "c", "Tennis": "d", "Cricket": "e",
         "Boxing": "f", "Soccer - Association": "z"}
LISTED = {
    "a": [market("2.1", "Lions v Cats", "AFL", {"Lions": 1.5, "Cats": 2.8}),
          market("2.2", "Reserves", "AFL Reserves", {"A": 1.5, "B": 2.8}),
          market("2.3", "Lions v Cats", "AFL", {"Lions": 1.9, "Cats": 1.9}, code="HANDICAP"),
          market("2.4", "Line", "AFL", {"Over": 1.9, "Under": 1.9}, code="HANDICAP", betting="LINE")],
    "b": [market("3.1", "Broncos v Storm", "NRL Premiership", {"Broncos": 1.8, "Storm": 2.1}, hours=30)],
    "c": [market("4.1", "Kings v Heat", "Australian NBL", {"Kings": 1.8, "Heat": 2.1})],
    "d": [market("5.1", "Sinner v Alcaraz", "Australian Open 2027", {"Sinner": 1.7, "Alcaraz": 2.3})],
    "e": [market("6.1", "Scorchers v Sixers", "Big Bash League", {"Scorchers": 1.6, "Sixers": 2.5}, hours=100),
          market("6.2", "W", "Women's Big Bash League", {"X": 1.6, "Y": 2.5})],
    "f": [market("7.1", "Tszyu v Opponent", "Boxing Matches", {"Tszyu": 1.4, "Opponent": 3.2})],
}
OUTRIGHT = market("2.9", "Premiership", "AFL", {"Lions": 4.0, "Cats": 6.0}, code="OUTRIGHT_WINNER", hours=2000)


class Client:
    def call(self, method, payload):
        if method == "listEventTypes":
            return [{"eventType": {"id": i, "name": n}} for n, i in TYPES.items()]
        if method == "listMarketCatalogue":
            wanted = payload["filter"]
            if "marketStartTime" not in wanted:
                return [OUTRIGHT[0]] if "a" in wanted["eventTypeIds"] else []
            return [m for i in wanted["eventTypeIds"] for m, _ in LISTED.get(i, [])]
        books = {m["marketId"]: b for rows in LISTED.values() for m, b in rows}
        books["2.9"] = OUTRIGHT[1]
        return [books[i] for i in payload["marketIds"]]


def load():
    conn = db.connect()
    fetcher.fetch_sports(conn, Client(), NOW)
    conn.close()


def kinds():
    return dict(store.run(lambda c: c.execute("SELECT market_id, market_type FROM market").fetchall()))


def owner_headers():
    conn = db.connect()
    who = auth.join(conn, "p" * 20)
    with conn:
        conn.execute("UPDATE members SET owner = 1, can_settle = 1 WHERE member_id = ?", (who["member_id"],))
    conn.close()
    return {"Authorization": "Bearer " + who["token"]}


def test_only_mapped_types_and_allowed_competitions_are_stored():
    load()
    assert set(sports.event_types(Client()).values()) == {"AFL", "NRL", "NBA", "TENNIS", "CRICKET", "COMBAT"}
    assert kinds() == {"2.1": "MATCH", "2.3": "LINE", "2.9": "FUTURES", "3.1": "MATCH", "5.1": "MATCH",
                       "6.1": "MATCH", "7.1": "MATCH"}
    counts = {r["id"]: r["markets"] for r in store.run(lambda c: boards.counts(c, NOW))}
    assert counts["AFL"] == 2 and counts["NBA"] == 0 and counts["COMBAT"] == 1
    assert store.run(lambda c: c.execute("SELECT COUNT(*) FROM trial_ticket").fetchone()[0]) == 0


def test_two_way_separation_band():
    """A two-way pick clears separation from 62.5% up, and never clears coverage without data."""
    assert fusion.separation_needed(2) == 1.25
    for share, clears in ((0.70, True), (0.55, False)):
        read = {1: share, 2: 1 - share}
        reads = agent_read.Reads({"AFL_STRUCTURE": read, "AFL_FORM": read}, {1: share, 2: 1 - share}, set(), set(),
                                 None, None, NOW, stub=False)
        prices = {1: 1 / share, 2: 1 / (1 - share)}
        failed = fusion.fuse("AFL", prices, reads, NOW)["failed"]
        assert ("separation" not in failed) is clears and "coverage" in failed


def test_boards_follow_the_horizons_and_say_market_only():
    load()
    day = store.run(lambda c: boards.build(c, "48h", NOW, 0.05))
    week = store.run(lambda c: boards.build(c, "week", NOW, 0.05))
    assert "6.1" not in {r["market_id"] for r in day["singles"]} and "6.1" in {r["market_id"] for r in week["singles"]}
    assert all(r["market_only"] and r["ev"] < 0 for r in week["singles"])
    assert [r["p"] for r in week["singles"]] == sorted((r["p"] for r in week["singles"]), reverse=True)
    assert week["multis"] == []  # two market-only legs are never combined
    assert week["best"] and len(week["best"]) <= 20
    for sport in markets.RAIL:
        assert sum(sport in r["sports"] for r in week["best"]) <= 3


def test_a_model_pick_makes_multis_with_one_market_only_leg():
    load()
    store.run(lambda c: c.execute(
        "INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, "
        "selection_source, confidence, gates_failed) VALUES ('m','7.1','MATCH','betfair_au','Tszyu',1,'FUSION',0.7,'')"))
    built = store.run(lambda c: boards.build(c, "48h", NOW, 0.05))
    assert built["multis"]
    for multi in built["multis"]:
        assert len(multi["sports"]) == 2 == len(set(multi["sports"])) and multi["price"] >= 2.0
        assert sum(leg["market_only"] for leg in multi["legs"]) == 1
    assert not built["best"][0]["market_only"]


def test_search_finds_runner_meeting_and_sport():
    load()
    for words, market_id in (("sinner", "5.1"), ("lions v", "2.1"), ("cricket", "6.1")):
        assert market_id in {r["market_id"] for r in store.run(lambda c: boards.search(c, words, NOW))}
    with pytest.raises(ValueError):
        store.run(lambda c: boards.search(c, "a", NOW))


def test_futures_book_locks_at_the_price_and_stays_off_the_boards():
    load()
    client, head = app.test_client(), owner_headers()
    body = {"market_id": "2.9", "runner": "Lions", "stake": 12}
    assert client.post("/futures/add", json={**body, "stake": 5}, headers=head).status_code == 400
    assert client.post("/futures/add", json=body, headers=head).get_json()["price_taken"] == 4.0
    store.run(lambda c: c.execute("INSERT INTO quote_history VALUES ('2.9','Lions',3.2,?)", (iso(1),)))
    held = client.get("/futures", headers=head).get_json()["book"][0]
    assert held["stake"] == 12 and held["clv"] == 25.0
    assert client.get("/cards", headers=head).get_json()["cards"] == []
    week = client.get("/boards?horizon=week", headers=head).get_json()
    assert "2.9" not in {r["market_id"] for r in week["singles"]}
    assert all(o["url"] == "" for o in week["operators"])


def test_price_drift_pushes_a_little_and_a_slow_market_drops(monkeypatch):
    base = {"X": {1: 0.5, 2: 0.5}}
    pushed = fusion.pool(base, None, 0.0, drift={1: 0.1 * 0.4})
    assert 0.5 < pushed[1] < 0.52
    with pytest.raises(TimeoutError):
        signals._within(0.05, lambda gone: time.sleep(0.3))
    assert signals._within(1, lambda gone: 7) == 7


def test_authorities_are_listed_for_every_sport():
    rows = store.run(lambda c: c.execute("SELECT sport, market_type FROM settlement_authority").fetchall())
    for sport in ("AFL", "NRL", "NBA", "CRICKET", "TENNIS", "COMBAT"):
        assert (sport, "MATCH") in rows and (sport, "LINE") in rows
    assert sum(1 for r in rows if r[1] == "FUTURES") == 2
