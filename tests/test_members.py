from datetime import datetime, timedelta, timezone

import pytest

import app as app_module
import auth
import db


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "members.sqlite"))
    monkeypatch.setenv("TEST_TOKEN_1", f"unit-one:{datetime.now(timezone.utc).isoformat()}")
    monkeypatch.setenv("SERVICE_TOKEN", "g" * 40)
    db.init_db()
    app_module._hits.clear()
    return app_module.app.test_client()


def head(token):
    return {"Authorization": f"Bearer {token}"}


def sql(statement, args=()):
    conn = db.connect()
    with conn:
        found = conn.execute(statement, args).fetchall()
    conn.close()
    return found


def member(client, device="", approved=True):
    joined = client.post("/join", json={"device": device}).get_json()
    if approved:
        sql("UPDATE members SET can_settle = 1 WHERE member_id = ?", (joined["member_id"],))
    return joined


def locked_result(client, token, sport="TB", kind="MATCH", url="https://www.racingwa.com.au/r"):
    start = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime(auth.UTC_FORMAT)
    a = head(token)
    market = {"market_id": "M", "sport": sport, "market_type": kind, "event_start_utc": start}
    if kind == "FUTURES":
        market["scheduled_conclusion_utc"] = start
    if sport == "TB":
        market["state"] = "WA"  # no state, no settlement
    assert client.post("/market", headers=a, json=market).status_code == 200
    client.post("/ticket", headers=a, json={"ticket_id": "T", "market_id": "M", "operator_id": "betfair_au",
                                            "selection": "S", "stake": 1})
    client.post("/lock", headers=a, json={"ticket_id": "T", "price_taken": 3.0})
    return client.post("/settle", headers=a, json={"result_id": "R", "ticket_id": "T", "outcome": "WIN",
                                                   "official_source_url": url})


def row(client, token):
    return client.get("/ledger", headers=head(token)).get_json()


PHONE = "a1b2c3d4e5f60718"


def test_opening_signs_in_read_only_and_the_same_phone_is_the_same_member(client):
    assert client.get("/me", headers=head("unit-one")).status_code == 200  # no member yet
    first = member(client, PHONE, approved=False)
    assert client.get("/ledger", headers=head(first["token"])).status_code == 200
    assert client.post("/settle", json={}, headers=head(first["token"])).status_code == 403
    assert client.get("/me", headers=head("unit-one")).status_code == 401
    again = client.post("/join", json={"device": PHONE}).get_json()
    assert again["member_id"] == first["member_id"] and sql("SELECT COUNT(*) FROM members") == [(1,)]
    assert client.get("/me", headers=head(first["token"])).status_code == 401


def test_a_signed_in_member_is_bound_to_its_phone(client):
    first = member(client)
    same = client.post("/join", json={"device": PHONE}, headers=head(first["token"])).get_json()
    assert same == {"member_id": first["member_id"]}
    back = client.post("/join", json={"device": PHONE}).get_json()
    assert back["member_id"] == first["member_id"]


def test_use_renews_and_a_lapsed_token_stays_lapsed(client):
    token = member(client)["token"]
    soon = (datetime.now(timezone.utc) + timedelta(days=2)).strftime(auth.UTC_FORMAT)
    sql("UPDATE members SET expires_at_utc = ?", (soon,))
    assert client.get("/me", headers=head(token)).get_json()["expires_at_utc"] > soon
    sql("UPDATE members SET expires_at_utc = '2020-01-01T00:00:00Z'")
    assert client.get("/me", headers=head(token)).status_code == 401


def test_self_confirm_is_explicit_marked_and_only_when_alone(client):
    token = member(client)["token"]
    a = head(token)
    assert locked_result(client, token).status_code == 200
    assert client.post("/confirm", headers=a, json={"result_id": "R"}).status_code == 400
    assert client.post("/confirm", headers=a, json={"result_id": "R", "self_confirm": True}).status_code == 200
    ledger = row(client, token)
    assert ledger["rows"][0]["confirm_status"] == "SELF-CONFIRMED"
    assert ledger["trial_state"] == "PENDING" and ledger["chain"]["status"] == "VERIFIED"
    second = head(member(client)["token"])
    assert client.post("/confirm", headers=second, json={"result_id": "R"}).status_code == 200
    assert row(client, token)["rows"][0]["confirm_status"] == "CONFIRMED"


def test_self_confirm_is_refused_when_a_second_member_exists(client):
    token = member(client)["token"]
    member(client)
    assert locked_result(client, token).status_code == 200
    body = {"result_id": "R", "self_confirm": True}
    assert client.post("/confirm", headers=head(token), json=body).status_code == 400


def test_futures_must_cite_the_registered_authority(client):
    token = member(client)["token"]
    wrong = locked_result(client, token, "AFL", "FUTURES", "https://www.racingwa.com.au/x")
    assert wrong.status_code == 400
    right = client.post("/settle", headers=head(token), json={
        "result_id": "R", "ticket_id": "T", "outcome": "WIN", "official_source_url": "https://www.afl.com.au/x"})
    assert right.status_code == 200 and row(client, token)["rows"][0]["authority"] == "afl.com.au"


def test_the_service_token_cannot_write(client):
    service = head("g" * 40)
    assert client.post("/settle", headers=service, json={}).status_code == 400
    for path, body in (("/settle", {"result_id": "R"}), ("/market", {}), ("/confirm", {})):
        assert client.post(path, headers=service, json=body).status_code == 403


def test_the_owner_phone_never_lapses(client):
    token = member(client, PHONE)["token"]
    sql("UPDATE members SET expires_at_utc = '2020-01-01T00:00:00Z'")
    assert client.get("/me", headers=head(token)).status_code == 401
    sql("UPDATE members SET owner = 1")
    assert client.get("/me", headers=head(token)).get_json()["owner"] is True
    back = client.post("/join", json={"device": PHONE}).get_json()
    assert client.get("/me", headers=head(back["token"])).get_json()["owner"] is True
