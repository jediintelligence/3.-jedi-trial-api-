from datetime import datetime, timedelta, timezone

import pytest

import app as app_module
import db
import engine
from app import app


def _iso(hours_ago=0):
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("TEST_TOKEN_1", f"unit-one:{_iso()}")
    monkeypatch.setenv("TEST_TOKEN_2", f"unit-two:{_iso()}")
    app_module._hits.clear()
    return app.test_client()


def test_health_is_open(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.is_json
    assert "Strict-Transport-Security" in r.headers


@pytest.mark.parametrize("header", [None, "Bearer wrong", "unit-one", "Bearer "])
def test_bad_auth_rejected(client, header):
    headers = {"Authorization": header} if header else {}
    assert client.post("/settle", json={}, headers=headers).status_code == 401


@pytest.mark.parametrize("token", ["unit-one", "unit-two"])
def test_both_tokens_accepted(client, token):
    r = client.post("/settle", data="x", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 400


def _post(client, token="unit-one"):
    return client.post("/settle", data="x", headers={"Authorization": f"Bearer {token}"})


@pytest.mark.parametrize("value", [
    f"unit-one:{_iso(25)}", f"unit-one:{_iso(-2)}", "unit-one",
    "unit-one:not-a-date", "unit-one:2026-12-26T10:00:00",
])
def test_expired_or_malformed_token_rejected(client, monkeypatch, value):
    monkeypatch.setenv("TEST_TOKEN_1", value)
    assert _post(client).status_code == 401


def test_rate_limit_is_per_token(client):
    assert all(_post(client).status_code == 400 for _ in range(60))
    assert _post(client).status_code == 429
    assert _post(client, "unit-two").status_code == 400


def _settle(client, body):
    return client.post("/settle", json=body, headers={"Authorization": "Bearer unit-one"})


def test_settle_locked_ticket(client):
    conn = db.connect()
    with conn:
        conn.execute("INSERT OR IGNORE INTO market (market_id, sport, market_type, event_start_utc) "
                     "VALUES ('M1','TB','MATCH','2099-01-01T00:00:00Z')")
        conn.execute("INSERT OR IGNORE INTO market_state VALUES ('M1','WA')")
        conn.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, selection, stake, operator_id) "
                     "VALUES ('T1','M1','MATCH','H1',10.0,'palmerbet')")
    engine.lock_ticket(conn, "T1", 2.5)
    conn.close()
    body = {"result_id": "R1", "ticket_id": "T1", "outcome": "WIN",
            "official_source_url": "https://racingwa.com.au/r1"}
    r = _settle(client, body)
    assert r.status_code == 200 and r.get_json()["confirm_status"] == "UNCONFIRMED"
    assert _settle(client, body).status_code == 400
    assert _settle(client, {**body, "confirmed_by": "someone"}).status_code == 400


def test_operators_and_index_seeded():
    conn = db.connect()
    rows = dict(conn.execute("SELECT operator_id, commission_rate FROM operator_registry"))
    assert len(rows) == 9 and rows["betfair_au"] == "0.05" and rows["bet365"] == "0.00"
    ok = {r[0] for r in conn.execute("SELECT operator_id FROM operator_registry WHERE health = 'OK'")}
    assert ok == {"palmerbet", "bet365"}
    # OK is never claimed without a link, terms and who checked it.
    assert conn.execute("SELECT COUNT(*) FROM operator_registry WHERE health = 'OK' AND (deep_link_template IS NULL "
                        "OR terms_url IS NULL OR verified_by IS NULL OR verified_at IS NULL)").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM operator_market_type").fetchone() == (13,)
    assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'idx_trial_result_ticket_id'").fetchone()
    conn.close()


def test_probe_needs_a_token(client, monkeypatch):
    import probe
    monkeypatch.delenv("PROBE_ENABLED", raising=False)
    monkeypatch.delenv("RELAY_SECRET", raising=False)
    assert client.get("/probe", headers={"Authorization": "Bearer unit-one"}).status_code == 404
    monkeypatch.setenv("PROBE_ENABLED", "1")
    monkeypatch.setattr(probe, "check", lambda req: "BLOCKED status=403 body=HTML")
    assert client.get("/probe").status_code == 401
    r = client.get("/probe", headers={"Authorization": "Bearer unit-one"})
    assert set(r.get_json()["results"]) == {"login", "listEventTypes"}
