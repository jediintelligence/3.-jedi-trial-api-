import json
from datetime import datetime, timezone
from pathlib import Path

import agent_read
import db
import fetcher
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


def test_form_record():
    record = racecard.form_record("1x0-f2")
    assert [r["place"] for r in record["runs"]] == [1, 10, None, 2]
    assert (record["spells"], record["wins"], record["last_place"], record["recent_average"]) == (1, 1, 2, 4.33)
    assert racecard.form_record("") is None and racecard.form_record(None) is None


def card(barriers, forms):
    return {"runners": [{"selectionId": i, "runnerName": f"{i}. R{i}", "metadata": {
        "CLOTH_NUMBER": str(i), "STALL_DRAW": str(b), "WEIGHT_VALUE": str(54 + i),
        "JOCKEY_NAME": "J", "FORM": f}} for i, (b, f) in enumerate(zip(barriers, forms), 1)]}


def test_racecard_agents_read_only_what_they_have(monkeypatch):
    monkeypatch.delenv("JEDI_ALLOW_STUB", raising=False)
    reader = agent_read.reader_for({"1": card([1, 5, 9], ["111", "555", "999"])}, {"1": "R1 1200m Mdn"})
    reads = reader.read("1", "TB", [1, 2, 3], None)
    assert set(reads.probs) == {"TB_STRUCTURE", "TB_FORM"} and reads.skeptic == {}
    assert abs(sum(reads.probs["TB_FORM"].values()) - 1) < 1e-9
    assert reads.probs["TB_FORM"][1] > reads.probs["TB_FORM"][3]
    assert reads.features == {"barrier", "weight", "jockey", "distance", "recent_form"}
    assert (reads.slope, reads.psi, reads.stub, reads.calibrated) == (None, None, False, False)
    other = agent_read.RacecardReader({"1": card([1, 5, 9], ["", "", ""])}).read("1", "TB", [1, 2, 3], None)
    assert set(other.probs) == {"TB_STRUCTURE"}  # no form, no form read
    assert other.probs["TB_STRUCTURE"] == reads.probs["TB_STRUCTURE"]


def test_unmeasured_gates_keep_uncalibrated_reads_from_firing(monkeypatch):
    monkeypatch.delenv("JEDI_ALLOW_STUB", raising=False)
    reader = agent_read.reader_for({"1": card([1, 5, 9], ["111", "555", "999"])}, {"1": "R1 1200m Mdn"})
    ticket = fetcher.choose("1", "TB", [(1, "a", 2.5), (2, "b", 3.0), (3, "c", 4.0)], reader,
                            datetime.now(timezone.utc))
    assert ticket["source"] == "FAVOURITE" and {"quorum", "slope", "psi"} <= set(ticket["failed"])


def test_switch_brings_back_the_stub(monkeypatch):
    monkeypatch.setenv("JEDI_ALLOW_STUB", "1")
    assert isinstance(agent_read.reader_for({}), agent_read.StubReader)
