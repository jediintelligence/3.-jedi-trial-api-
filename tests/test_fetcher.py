import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

import db
import engine
import fetcher
from backend import markets

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "betfair_delayed.json").read_text())
NOW = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)
EPOCH = NOW.timestamp()


def fake_http(status=200):
    def http(url, headers, data):
        if url == fetcher.LOGIN_URL:
            return 200, {"status": "SUCCESS", "token": "session-secret"}
        if status != 200:
            return status, None
        return 200, FIXTURE["catalogue" if "Catalogue" in url else "books"]
    return http


def client(status=200):
    return fetcher.Betfair("key", "user", "pass", http=fake_http(status))


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "f.sqlite"))
    db.init_db()
    monkeypatch.setattr(markets, "PRICE_WINDOW_MINUTES", 24 * 60)
    monkeypatch.setattr(markets, "BOOK_RANGE", (0.5, 1.5))  # the recorded two-runner books are short
    monkeypatch.setattr(markets, "PRICE_PULL_GAP_MINUTES", 0)
    monkeypatch.setattr(markets, "PULL_LEAD_MINUTES", 10**6)
    c = db.connect()
    yield c
    c.close()


def cycle(conn, now=NOW, epoch=EPOCH):
    """The catalogue, then the prices."""
    ok, message = fetcher.run(conn, client(), now=now, now_epoch=epoch)
    assert ok, message
    return fetcher.price(conn, client(), now=now)


def test_start_times_are_utc_and_started_or_eastern_markets_get_no_ticket(conn):
    cycle(conn)
    starts = dict(conn.execute("SELECT market_id, event_start_utc FROM market"))
    assert starts == {"1.1": "2026-12-26T10:30:00Z", "1.2": "2026-12-26T12:15:00Z",
                      "1.3": "2026-12-26T11:00:00Z", "1.4": "2026-12-26T06:00:00Z",
                      "1.5": "2026-12-26T11:00:00Z"}  # every Australian state
    assert dict(conn.execute("SELECT market_id, sport FROM market"))["1.2"] == "HRN"
    ids = [r[0] for r in conn.execute("SELECT ticket_id FROM trial_ticket ORDER BY 1")]
    assert ids == ["BF-1.1", "BF-1.2", "BF-1.3", "BF-1.5"]
    assert {r[0] for r in conn.execute("SELECT selection_source FROM trial_ticket")} == {"FAVOURITE"}
    assert conn.execute("SELECT fused_price FROM quote WHERE ticket_id='BF-1.1'").fetchone() == (2.4,)  # the best back, not the midpoint


def test_locked_rows_survive_a_second_run(conn, monkeypatch):
    cycle(conn)
    monkeypatch.setattr(engine, "now_utc", lambda: "2026-12-26T09:00:00Z")
    engine.lock_ticket(conn, "BF-1.1", 2.5)
    before = conn.execute("SELECT * FROM trial_ticket WHERE ticket_id='BF-1.1'").fetchone()
    conn.execute("UPDATE trial_ticket SET selection='stale' WHERE ticket_id='BF-1.3'")
    conn.commit()
    message = cycle(conn, epoch=EPOCH + 1801)
    assert "3 racing tickets" in message, message
    assert conn.execute("SELECT * FROM trial_ticket WHERE ticket_id='BF-1.1'").fetchone() == before
    assert conn.execute("SELECT selection FROM trial_ticket WHERE ticket_id='BF-1.3'").fetchone() == ("1.3 One",)


@pytest.mark.parametrize("status,expected", [
    (402, "CRITICAL:HTTP_402:MISSED"), (503, "RED:HTTP_503"), (0, "RED:HTTP_0"),
    (403, "RED:TRANSPORT_ERROR:API_REFUSED")])
def test_failures_write_nothing(conn, status, expected):
    assert fetcher.run(conn, client(status), now=NOW, now_epoch=EPOCH) == (False, expected)
    assert conn.execute("SELECT COUNT(*) FROM trial_ticket").fetchone() == (0,)


def test_missing_credentials_are_red_without_a_request(monkeypatch, capsys):
    for name in fetcher.ENV:
        monkeypatch.delenv(name, raising=False)
    assert fetcher.main() == 1
    assert capsys.readouterr().out.startswith("RED ")


def test_store_keeps_venue_and_race(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "v.db"))
    import db
    db.init_db()
    conn = db.connect()
    market = {"market_id": "1.1", "sport": "TB", "event_start_utc": "2099-01-01T05:00:00Z",
              "venue": "Bunbury", "race_no": "2", "market_name": "R2 1400m Mdn"}
    now = datetime.now(timezone.utc)
    fetcher.store(conn, [market], [], now)
    fetcher.store(conn, [dict(market, venue=None, race_no=None, market_name=None)], [], now)
    row = conn.execute("SELECT venue, race_no, market_name FROM market").fetchone()
    assert tuple(row) == ("Bunbury", "2", "R2 1400m Mdn")


def test_each_cycle_keeps_one_price_per_runner_for_open_races(conn):
    cycle(conn)
    cycle(conn, NOW.replace(minute=31), EPOCH + 1860)
    rows = conn.execute("SELECT market_id, runner, COUNT(*) FROM quote_history GROUP BY 1, 2").fetchall()
    assert rows and {count for _, _, count in rows} == {2}
    assert "1.4" not in {market for market, _, _ in rows}  # already started
    selected = dict(conn.execute("SELECT market_id, selection FROM trial_ticket"))
    assert all((market, name) in {(m, r) for m, r, _ in rows} for market, name in selected.items())


def test_cards_and_status_serve_what_was_fetched(conn, monkeypatch):
    import app as app_module
    import views
    cycle(conn)
    monkeypatch.setattr(engine, "now_utc", lambda: "2026-12-26T09:00:00Z")
    monkeypatch.setitem(app_module.app.before_request_funcs, None, [])
    web = app_module.app.test_client()
    card = web.get("/cards/BF-1.1").get_json()
    assert card["card"]["price"] == 2.4 and card["card"]["points"] == [2.4]
    assert {r["name"] for r in card["runners"]} >= {card["card"]["selection"]}
    assert all(r["points"] for r in card["runners"])
    assert web.get("/status").get_json()["last_fetch_utc"] == "2026-12-26T09:00:00Z"
    assert views.price_lines(conn, "no such market") == {}
