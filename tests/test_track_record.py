import json

import app as server
from backend import evidence, product, store, track_record
from tests.test_evidence import NOW, Exchange, clean, race, record  # noqa: F401 (clean gives each test its own database)


def lock(n, pick, stake, price, market=None):
    store.run(lambda c: c.execute(
        "INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, price_taken, chain_seq) "
        "VALUES (?,?,'MATCH','betfair_au',?,?,?,?)", (n, market or f"1.{n}", pick, stake, price, int(n))))


def test_it_adds_up_to_the_same_total_everywhere():
    race("1.1", start=-300)
    race("1.2", start=-60)
    race("1.3", start=30)
    lock("1", "Bravo", 3.0, 3.0)
    lock("2", "Alpha", 1.0, 2.0)
    lock("3", "Alpha", 1.0, 2.0)
    record(Exchange())
    found = store.run(lambda c: track_record.build(c, NOW))
    net = store.run(evidence.scoreboard)["record"]["net_dollars"]
    assert found["total"]["net_dollars"] == net == found["line"][-1][1]
    assert net == round(sum(d["net_dollars"] for d in found["days"]), 2) == round(sum(g["net_dollars"] for g in found["grid"]), 2)
    assert sum(g["bets"] for g in found["grid"]) == 2 and len(found["line"]) == 2
    assert [(p["id"], p["state"]) for p in found["picks"]] == [("3", None), ("2", "LOSER"), ("1", "WINNER")]


def test_the_big_five_legs_are_ticked_off():
    race("1.1", start=-300)
    race("1.3", start=30)
    record(Exchange())
    day = NOW.astimezone(track_record.boards.PERTH).strftime("%Y-%m-%d")
    kept = {"big": {"10": [[.1, 10.0, [["1.1", "Bravo"], ["1.3", "Alpha"]]], [.1, 10.0, [["1.1", "Alpha"], ["1.3", "Alpha"]]]]}}
    store.run(lambda c: c.execute("INSERT INTO coach_note (ticket_id, sport, gate, note, structural, created_at_utc, cost) "
                                  "VALUES (?,'ALL','none recorded',?,0,'2026-01-01T00:00:00Z',0)", ("TOP-" + day, json.dumps(kept))))
    found = store.run(lambda c: track_record.build(c, NOW))["big"]
    assert found["day"] == day and [m["state"] for m in found["lists"]["10"]] == ["alive", "lost"]
    assert [leg["state"] for leg in found["lists"]["10"][0]["legs"]] == ["WINNER", None]


def test_it_answers_when_nothing_is_recorded():
    found = product.record_data()
    assert found["picks"] == [] and found["big"] is None and found["tests"] is not None
    assert server.app.test_client().get("/record").status_code == 401
