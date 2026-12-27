import json
from pathlib import Path

import db
import racecard

SAVED = json.loads((Path(__file__).parent / "fixtures/betfair_racecard.json").read_text())
DETAILS = {m["marketId"]: m for m in SAVED["catalogue"]}


def market(market_id, sport, name):
    return {"market_id": market_id, "sport": sport, "market_name": name}


def test_race_name():
    assert racecard.race("R6 1400m CL2") == ("6", 1400, "CL2")
    assert racecard.race("Feature Race") == (None, None, None)


def test_horse_and_greyhound_rows():
    one, two = racecard.runners("TB", DETAILS["1.1"])
    assert (one["saddlecloth"], one["name"], one["barrier"], one["weight"], one["jockey"]) == (
        1, "One", 4, 58.5, "A Rider")
    assert (two["barrier"], two["weight"], two["jockey"]) == (None, None, None)
    assert [r["barrier"] for r in racecard.runners("GRY", DETAILS["1.3"])] == [1, None]


def test_bad_shape_is_logged_and_the_market_is_kept(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "r.db"))
    db.init_db()
    conn = db.connect()
    with conn:
        for market_id in ("1.1", "1.2", "1.4"):
            conn.execute("INSERT INTO market (market_id, sport, market_type) VALUES (?, 'TB', 'MATCH')",
                         (market_id,))
    markets = [market("1.1", "TB", "R6 1400m CL2"), market("1.2", "TB", "R7 1200m Mdn"),
               market("1.4", "TB", "R8 1000m Hcp")]  # 1.4 has no racecard at all
    assert racecard.store(conn, markets, DETAILS) == 1
    log = capsys.readouterr().out
    assert "RACECARD_PARSE_FAILED market=1.2" in log and "RACECARD_PARSE_FAILED market=1.4" in log
    assert conn.execute("SELECT COUNT(*) FROM market").fetchone()[0] == 3
    assert conn.execute("SELECT COUNT(*) FROM runner").fetchone()[0] == 2
    assert conn.execute("SELECT distance_m, race_class FROM market WHERE market_id = '1.2'"
                        ).fetchone() == (1200, "Mdn")


def test_held_markets_are_not_requested_again():
    calls = []

    class Client:
        def call(self, method, payload):
            calls.append(payload["filter"]["marketIds"])
            return [DETAILS["1.1"]]

    racecard._cache.clear()
    assert list(racecard.fetch(Client(), ["1.1"])) == ["1.1"]
    racecard.fetch(Client(), ["1.1"])
    assert calls == [["1.1"]]
    racecard._cache.clear()
