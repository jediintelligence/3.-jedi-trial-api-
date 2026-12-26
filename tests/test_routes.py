from datetime import datetime, timezone

import pytest

import app as app_module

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
    market = {"market_id": "RM", "sport": "TB", "market_type": "MATCH",
              "event_start_utc": "2099-01-01T00:00:00Z"}
    assert post("/market", market).status_code == 200
    assert post("/market", market).status_code == 400
    legs = [{"ticket_leg_id": f"RL{i}", "market_id": "RM", "selection": "H", "odds": o}
            for i, o in enumerate((2.5, 2.0))]
    ticket = {"ticket_id": "RT", "market_id": "RM", "selection": "MULTI", "stake": 10, "legs": legs}
    assert post("/ticket", ticket).status_code == 200
    assert post("/lock", {"ticket_id": "RT", "price_taken": 5.0}).status_code == 200
    single = {"result_id": "RS", "ticket_id": "RT", "outcome": "WIN", "official_source_url": URL}
    assert post("/settle", single).status_code == 400
    body = {"result_id": "RR", "ticket_id": "RT", "official_source_url": URL,
            "leg_outcomes": [{"ticket_leg_id": f"RL{i}", "outcome": "WIN"} for i in range(2)]}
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
