from datetime import datetime, timedelta, timezone

import gate


def _env(monkeypatch):
    now = datetime.now(timezone.utc)
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    monkeypatch.setenv("STAGING_BASE_URL", "https://staging.invalid")
    monkeypatch.setenv("TEST_TOKEN_1", f"secret-one:{now.isoformat()}")
    monkeypatch.setenv("TEST_TOKEN_2", f"secret-two:{(now - timedelta(hours=30)).isoformat()}")


def _server():
    count = [0]

    def fetch(url, token=None, post=False):
        if url.startswith("http://"):
            return 301, {"Location": "https://staging.invalid/health"}
        if not post:
            return 200, {"Strict-Transport-Security": "max-age=31536000"}
        if token != "secret-one":
            return 401, {}
        count[0] += 1
        return (400 if count[0] <= 60 else 429), {}

    return fetch


def test_all_pass_without_printing_tokens(monkeypatch, capsys):
    _env(monkeypatch)
    assert gate.run(_server()) == 0
    out = capsys.readouterr().out
    assert out.count("PASS") == 6 and "secret" not in out


def test_transport_error_is_red_exit_1(monkeypatch, capsys):
    _env(monkeypatch)

    def down(*args, **kwargs):
        raise gate.TransportError("URLError")

    assert gate.run(down) == 1
    assert "RED   transport error" in capsys.readouterr().out
