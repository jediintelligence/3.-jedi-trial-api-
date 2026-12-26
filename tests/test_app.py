from datetime import datetime, timedelta, timezone

import pytest

import app as app_module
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


def test_engine_present():
    # Fails the Render build until engine.py is committed.
    from engine import settle_ticket
    assert callable(settle_ticket)
