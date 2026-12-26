import io
import urllib.error

import fetcher
import scheduler


class Reply(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_probe_words():
    req = scheduler._requests()["login"]
    assert req.get_header("X-application") == "probe-placeholder"

    def refused(body):
        def opener(r, timeout):
            raise urllib.error.HTTPError(r.full_url, 403, "no", {}, io.BytesIO(body))
        return opener

    ok = lambda r, timeout: Reply(b'{"status":"FAIL","error":"INVALID_APP_KEY"}')
    assert scheduler.probe(req, ok) == "REACHABLE status=200 body=JSON error=INVALID_APP_KEY"
    assert scheduler.probe(req, refused(b'{"faultstring":"DSC-0018"}')).startswith("REACHABLE status=403")
    page = refused(b"<html><title>Attention Required! | Cloudflare</title></html>")
    assert scheduler.probe(req, page).startswith("BLOCKED status=403 body=HTML cloudflare")


def test_slow_run_does_not_stack():
    assert scheduler._busy.acquire(blocking=False)
    try:
        assert scheduler.Scheduler().tick() == "SKIP:BUSY"
    finally:
        scheduler._busy.release()


def test_refused_login_stops_retrying(monkeypatch):
    for name in fetcher.ENV:
        monkeypatch.setenv(name, "x")
    calls = []
    monkeypatch.setattr(fetcher, "run", lambda conn, client: calls.append(1) or
                        (False, "RED:TRANSPORT_ERROR:LOGIN_FAILED"))
    s = scheduler.Scheduler()
    s.tick()
    assert "stopped" in s.tick() and len(calls) == 1


def test_loop_never_starts_under_pytest(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    assert scheduler.start() is False
