from datetime import datetime, timezone

import db
import monitor

NOW = datetime(2026, 12, 28, tzinfo=timezone.utc)


def test_each_condition_alerts_on_both_channels_once(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "m.sqlite"))
    monkeypatch.setenv("NTFY_TOPIC", "t")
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
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    assert monitor.Monitor().test() == ("not configured", "not configured")
    monkeypatch.setenv("NTFY_TOPIC", "t")

    def refuse(*args):
        raise OSError("t")

    assert monitor.send_ntfy("a", "b", "default", refuse) == "FAILED OSError"
