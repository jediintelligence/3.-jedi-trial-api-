import io

import fetcher
import scheduler


class Reply(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_slow_run_does_not_stack():
    assert scheduler._busy.acquire(blocking=False)
    try:
        assert scheduler.Scheduler().tick() == "SKIP:BUSY"
    finally:
        scheduler._busy.release()


def test_refused_login_stops_retrying(monkeypatch):
    for name in (*fetcher.ENV, "RELAY_SECRET"):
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
