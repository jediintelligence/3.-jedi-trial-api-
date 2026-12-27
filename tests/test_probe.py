import io
import urllib.error

import probe


class Reply(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_probe_words():
    req = probe._requests()["login"]
    assert req.get_header("X-application") == "probe-placeholder"

    def refused(body):
        def opener(r, timeout):
            raise urllib.error.HTTPError(r.full_url, 403, "no", {}, io.BytesIO(body))
        return opener

    ok = lambda r, timeout: Reply(b'{"status":"FAIL","error":"INVALID_APP_KEY"}')
    assert probe.check(req, ok) == "REACHABLE status=200 body=JSON error=INVALID_APP_KEY"
    assert probe.check(req, refused(b'{"faultstring":"DSC-0018"}')).startswith("REACHABLE status=403")
    page = refused(b"<html><title>Attention Required! | Cloudflare</title></html>")
    assert probe.check(req, page).startswith("BLOCKED status=403 body=HTML cloudflare")


def test_relay_checks_appear_once_the_secret_is_set(monkeypatch):
    monkeypatch.setenv("RELAY_SECRET", "s" * 32)
    found = probe.all_requests()
    assert found["relay_login"].full_url.endswith("/betfair-relay/api/login")
    assert found["relay_login"].data == found["login"].data
    assert "relay_listEventTypes" in found


def test_relay_env_shows_names_and_never_values(monkeypatch):
    monkeypatch.delenv("RELAY_SECRET", raising=False)
    monkeypatch.setenv("RELAY_SECRET ", "q" * 40)
    seen = probe.relay_env()
    assert seen["'RELAY_SECRET '"] == "set"
    assert "q" * 40 not in str(seen)
