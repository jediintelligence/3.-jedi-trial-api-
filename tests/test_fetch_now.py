from datetime import datetime, timezone

import app as application
import fetcher
import scheduler


def test_needs_a_token():
    assert application.app.test_client().post("/fetch-now").status_code == 401


def test_reports_the_governor_and_respects_spacing(monkeypatch):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    monkeypatch.setenv("TEST_TOKEN_1", f"unit-one:{now}")
    for name in (*fetcher.ENV, "RELAY_SECRET"):
        monkeypatch.setenv(name, "x")
    monkeypatch.setattr(scheduler, "_scheduler", scheduler.Scheduler())
    monkeypatch.setattr(fetcher, "Betfair", lambda *a: object())
    fetched = []
    monkeypatch.setattr(fetcher, "collect", lambda *a: fetched.append(1))

    conn = application.db.connect()
    before = conn.execute("SELECT last_poll_epoch, hard_stop FROM quote_governor").fetchone()
    with conn:
        conn.execute("UPDATE quote_governor SET last_poll_epoch = ?, hard_stop = 0",
                     (datetime.now(timezone.utc).timestamp(),))
    try:
        reply = application.app.test_client().post(
            "/fetch-now", headers={"Authorization": "Bearer unit-one"}).get_json()
    finally:
        with conn:
            conn.execute("UPDATE quote_governor SET last_poll_epoch = ?, hard_stop = ?",
                         (before[0], before[1]))
        conn.close()
    assert reply == {"governor": "SKIP:SPACING_30MIN", "result": "SKIP:SPACING_30MIN"}
    assert not fetched
