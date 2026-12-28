from datetime import datetime, timedelta, timezone

import pytest

import app as app_module
import auth
import db


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "members.sqlite"))
    monkeypatch.setenv("TEST_TOKEN_1", f"unit-one:{datetime.now(timezone.utc).isoformat()}")
    db.init_db()
    app_module._hits.clear()
    return app_module.app.test_client()


def head(token):
    return {"Authorization": f"Bearer {token}"}


def approve(member_id):
    conn = db.connect()
    with conn:
        conn.execute("UPDATE members SET can_settle = 1 WHERE member_id = ?", (member_id,))
    conn.close()


def test_the_pair_works_until_a_member_exists(client):
    assert client.get("/me", headers=head("unit-one")).status_code == 200
    token = client.post("/join").get_json()["token"]
    assert client.get("/me", headers=head("unit-one")).status_code == 401
    assert client.get("/me", headers=head(token)).status_code == 200


def test_a_new_member_reads_but_cannot_write_until_approved(client):
    joined = client.post("/join").get_json()
    assert client.get("/ledger", headers=head(joined["token"])).status_code == 200
    for path in ("/settle", "/confirm", "/lock", "/ticket", "/market", "/fetch-now"):
        assert client.post(path, json={}, headers=head(joined["token"])).status_code == 403
    approve(joined["member_id"])
    assert client.post("/settle", json={}, headers=head(joined["token"])).status_code == 400


def test_settle_then_a_different_member_confirms(client):
    one, two = (client.post("/join").get_json() for _ in range(2))
    approve(one["member_id"])
    approve(two["member_id"])
    start = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime(auth.UTC_FORMAT)
    a = head(one["token"])
    assert client.post("/market", headers=a, json={"market_id": "M", "sport": "TB", "market_type": "MATCH",
                                                   "event_start_utc": start}).status_code == 200
    client.post("/ticket", headers=a, json={"ticket_id": "T", "market_id": "M", "operator_id": "betfair_au",
                                            "selection": "S", "stake": 1})
    client.post("/lock", headers=a, json={"ticket_id": "T", "price_taken": 3.0})
    assert client.post("/settle", headers=a, json={"result_id": "R", "ticket_id": "T", "outcome": "WIN",
                       "official_source_url": "https://www.racingwa.com.au/r"}).status_code == 200
    assert client.post("/confirm", headers=a, json={"result_id": "R"}).status_code == 400
    ledger = client.get("/ledger", headers=a).get_json()
    assert ledger["rows"][0]["confirm_status"] == "UNCONFIRMED" and ledger["blockers"]
    assert client.post("/confirm", headers=head(two["token"]), json={"result_id": "R"}).status_code == 200
    assert client.get("/ledger", headers=a).get_json()["blockers"] == []


def test_access_ends_after_the_trial(client):
    conn = db.connect()
    old = auth.join(conn, datetime.now(timezone.utc) - timedelta(days=auth.TRIAL_DAYS + 1))
    conn.close()
    assert client.get("/me", headers=head(old["token"])).status_code == 401
