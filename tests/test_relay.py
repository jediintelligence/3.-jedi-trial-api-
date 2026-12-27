import urllib.request

import pytest

import fetcher


def test_login_goes_to_the_relay_with_the_secret(monkeypatch):
    monkeypatch.setenv("RELAY_SECRET", "s" * 32)
    url, head = fetcher.relayed(fetcher.LOGIN_URL, {"X-Application": "k"})
    assert url == fetcher.RELAY_URL + "/api/login"
    assert head["x-relay-secret"] == "s" * 32 and head["x-region"] == "ap-southeast-2"


def test_secret_is_required_unless_direct(monkeypatch):
    for name in fetcher.ENV:
        monkeypatch.setenv(name, "x")
    monkeypatch.delenv("RELAY_SECRET", raising=False)
    monkeypatch.delenv("BETFAIR_ROUTE", raising=False)
    assert fetcher.missing_env() == ["RELAY_SECRET"]
    monkeypatch.setenv("BETFAIR_ROUTE", "direct")
    assert fetcher.missing_env() == []


def test_relay_fault_is_not_a_failed_login(monkeypatch):
    class Reply:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def getcode(self):
            return 401

        def read(self):
            return b'{"relay_error":"bad secret"}'

    monkeypatch.delenv("BETFAIR_ROUTE", raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: Reply())
    with pytest.raises(fetcher.FetchError, match="RELAY_REFUSED"):
        fetcher.Betfair("k", "u", "p").call("listMarketBook", {})
