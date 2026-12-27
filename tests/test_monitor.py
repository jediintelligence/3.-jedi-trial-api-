from datetime import datetime, timezone

import db
import monitor

NOW = datetime(2026, 12, 28, tzinfo=timezone.utc)


def test_each_condition_alerts_on_both_channels_once(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "m.sqlite"))
    monkeypatch.setenv("BOT_TOKEN", "b")
    monkeypatch.setenv("CHAT_ID", "1")
    monkeypatch.setenv("RESEND_API_KEY", "k")
    db.init_db()
    conn = db.connect()
    assert monitor.check(conn, "PASS", NOW) == []
    conn.execute("UPDATE quote_governor SET cycle_missed_count = 2 WHERE id = 1")
    conn.execute("UPDATE trial SET unconfirmed_count = 1 WHERE trial_id = 1")
    urls = []
    watcher = monitor.Monitor(lambda url, data, headers: urls.append(url) or 200)
    watcher.run(conn, "RED CRITICAL:HTTP_402:MISSED", NOW)
    assert len(urls) == 6  # three conditions, two channels
    watcher.run(conn, "PASS", NOW)
    assert len(urls) == 6  # unchanged: not repeated
    conn.close()


def test_unconfigured_and_failing_channels_say_so(monkeypatch):
    for name in ("BOT_TOKEN", "CHAT_ID", "RESEND_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert monitor.Monitor().test() == ("not configured", "not configured")
    monkeypatch.setenv("BOT_TOKEN", "secret")
    monkeypatch.setenv("CHAT_ID", "1")
    calls, pauses = [], []

    def refuse(url, *args):
        calls.append(url)
        raise OSError(url)

    assert monitor.send_telegram("a", "b", refuse, pauses.append) == "FAILED OSError"
    assert len(calls) == 2 and pauses == [monitor.RETRY_PAUSE_SECONDS]  # one retry, no token in the result
