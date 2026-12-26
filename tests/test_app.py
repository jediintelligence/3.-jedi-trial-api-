import pytest

from app import app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("TEST_TOKEN_1", "unit-one")
    monkeypatch.setenv("TEST_TOKEN_2", "unit-two")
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


def test_engine_present():
    # Fails the Render build until engine.py is committed.
    from engine import settle_ticket
    assert callable(settle_ticket)
