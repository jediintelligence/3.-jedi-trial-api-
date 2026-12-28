from datetime import datetime, timezone

import pytest

import app as app_module
import db
import engine

URL = "https://racingwa.com.au/r1"


@pytest.fixture
def post(monkeypatch):
    now = datetime.now(timezone.utc).isoformat()
    monkeypatch.setenv("TEST_TOKEN_1", f"unit-one:{now}")
    monkeypatch.setenv("TEST_TOKEN_2", f"unit-two:{now}")
    app_module._hits.clear()
    client = app_module.app.test_client()

    def send(path, body, token="unit-one"):
        return client.post(path, json=body, headers={"Authorization": f"Bearer {token}"})

    return send


def test_full_multi_flow(post):
    market = {"market_id": "RM", "sport": "TB", "market_type": "MATCH", "state": "WA",
              "event_start_utc": "2099-01-01T00:00:00Z"}
    assert post("/market", market).status_code == 200
    assert post("/market", market).status_code == 400
    legs = [{"ticket_leg_id": f"RL{i}", "market_id": "RM", "selection": "H", "odds": o}
            for i, o in enumerate((2.5, 2.0))]
    ticket = {"ticket_id": "RT", "market_id": "RM", "selection": "MULTI", "stake": 10, "legs": legs,
              "operator_id": "sportsbet"}
    no_operator = {k: v for k, v in ticket.items() if k != "operator_id"}
    assert post("/ticket", no_operator).status_code == 400
    assert post("/ticket", {**ticket, "operator_id": "nobody"}).status_code == 400
    r = post("/ticket", {**ticket, "operator_id": "betr"})
    assert r.status_code == 400 and "multis" in r.get_json()["error"]
    assert post("/ticket", ticket).status_code == 200  # rejected insert left nothing behind
    assert post("/lock", {"ticket_id": "RT", "price_taken": 5.0}).status_code == 200
    single = {"result_id": "RS", "ticket_id": "RT", "outcome": "WIN", "official_source_url": URL}
    assert post("/settle", single).status_code == 400
    body = {"result_id": "RR", "ticket_id": "RT", "official_source_url": URL,
            "leg_outcomes": [{"ticket_leg_id": f"RL{i}", "outcome": "WIN"} for i in range(2)]}
    assert post("/settle-multi", {**body, "commission_rate": 0}).status_code == 400
    r = post("/settle-multi", body)
    assert r.status_code == 200
    assert (r.get_json()["return"], r.get_json()["confirm_status"]) == (50.0, "UNCONFIRMED")
    assert post("/confirm", {"result_id": "RR"}).status_code == 400  # same token
    r = post("/confirm", {"result_id": "RR"}, "unit-two")
    assert r.status_code == 200 and r.get_json()["confirm_hash"]
    assert post("/confirm", {"result_id": "RR"}, "unit-two").status_code == 400


@pytest.mark.parametrize("path", ["/market", "/ticket", "/lock", "/confirm", "/settle", "/settle-multi"])
def test_routes_need_token_and_valid_body(post, path):
    assert post(path, {}, "wrong").status_code == 401
    assert post(path, {}).status_code == 400


@pytest.mark.parametrize("start,ok", [
    ("2020-01-01T00:00:00Z", False), ("2099-01-01T00:00:00Z", True), (None, True),
])
def test_lock_checks_every_leg_start(post, start, ok):
    key = str(start)[:4]
    post("/market", {"market_id": f"P{key}", "sport": "TB", "market_type": "MATCH", "state": "WA",
                     "event_start_utc": "2099-01-01T00:00:00Z"})
    leg_market = {"market_id": f"L{key}", "sport": "TB", "market_type": "MATCH", "state": "WA"}
    if start:
        leg_market["event_start_utc"] = start
    assert post("/market", leg_market).status_code == 200
    ticket = {"ticket_id": f"T{key}", "market_id": f"P{key}", "operator_id": "bet365",
              "selection": "MULTI", "stake": 10,
              "legs": [{"ticket_leg_id": f"G{key}", "market_id": f"L{key}", "selection": "H", "odds": 2.0}]}
    assert post("/ticket", ticket).status_code == 200
    r = post("/lock", {"ticket_id": f"T{key}", "price_taken": 2.0})
    assert r.status_code == (200 if ok else 400)


def test_commission_comes_from_ticket_operator(post):
    conn = db.connect()
    with conn:
        conn.execute("INSERT OR IGNORE INTO operator_registry (operator_id, health, commission_rate, "
                     "supports_multis, preferred_singles) VALUES ('op_comm','UNVERIFIED','0.05',1,0)")
    post("/market", {"market_id": "CM", "sport": "TB", "market_type": "MATCH", "state": "WA"})
    legs = [{"ticket_leg_id": f"CL{i}", "market_id": "CM", "selection": "H", "odds": o}
            for i, o in enumerate((2.5, 2.0))]
    post("/ticket", {"ticket_id": "CT", "market_id": "CM", "operator_id": "op_comm",
                     "selection": "MULTI", "stake": 10, "legs": legs})
    locked = post("/lock", {"ticket_id": "CT", "price_taken": 5.0}).get_json()
    row = conn.execute("SELECT lock_time_utc FROM trial_ticket WHERE ticket_id='CT'").fetchone()
    conn.close()
    assert locked["lock_hash"] == engine.sha256(
        f"CT|MULTI|CM|op_comm|5.00|10.00|{row[0]}|{locked['prev_hash']}")
    r = post("/settle-multi", {"result_id": "CR", "ticket_id": "CT", "official_source_url": URL,
             "leg_outcomes": [{"ticket_leg_id": f"CL{i}", "outcome": "WIN"} for i in range(2)]})
    assert r.get_json()["return"] == 48.0


def test_exchange_multi_pays_reduced_net_price(post):
    conn = db.connect()
    with conn:
        conn.execute("UPDATE operator_registry SET supports_multis = 1 WHERE operator_id = 'betfair_au'")
    try:
        assert post("/market", {"market_id": "XM", "sport": "TB", "market_type": "MATCH", "state": "WA"}).status_code == 200
        legs = [{"ticket_leg_id": f"XL{i}", "market_id": "XM", "selection": "H", "odds": o}
                for i, o in enumerate((2.5, 2.0))]
        assert post("/ticket", {"ticket_id": "XT", "market_id": "XM", "operator_id": "betfair_au",
                                "selection": "MULTI", "stake": 10, "legs": legs}).status_code == 200
        assert post("/lock", {"ticket_id": "XT", "price_taken": 5.0}).status_code == 200
        r = post("/settle-multi", {"result_id": "XR", "ticket_id": "XT", "official_source_url": URL,
                 "leg_outcomes": [{"ticket_leg_id": f"XL{i}", "outcome": "WIN"} for i in range(2)]})
        net_price = 1 + (2.5 * 2.0 - 1) * 0.95
        assert r.status_code == 200
        assert r.get_json()["return"] == pytest.approx(10 * net_price)
    finally:
        with conn:
            conn.execute("UPDATE operator_registry SET supports_multis = 0 WHERE operator_id = 'betfair_au'")
        conn.close()
