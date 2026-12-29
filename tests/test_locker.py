import json
from datetime import datetime, timedelta, timezone

import pytest

import db
import locker
import views
from backend import evidence

FMT = locker.UTC_FORMAT


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "lock.sqlite"))
    db.init_db()
    c = db.connect()
    yield c
    c.close()


def add(conn, ticket, minutes, source="FUSION", failed="", age=5, stub=0):
    now = datetime.now(timezone.utc)
    market = "M" + ticket
    conn.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc) VALUES (?, 'TB', 'MATCH', ?)",
                 (market, (now + timedelta(minutes=minutes)).strftime(FMT)))
    conn.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, "
                 "selection_source, gates_failed, stub) VALUES (?, ?, 'MATCH', 'betfair_au', 'Runner', 1.0, ?, ?, ?)",
                 (ticket, market, source, failed, stub))
    conn.execute("INSERT INTO quote VALUES (?, 3.4, ?)", (ticket, (now - timedelta(minutes=age)).strftime(FMT)))
    conn.execute("INSERT OR IGNORE INTO market_state (market_id, state) VALUES (?, 'WA')", (market,))
    conn.commit()


def test_only_a_passing_ticket_inside_the_lead_with_a_fresh_quote_locks(conn):
    add(conn, "DUE", 30)
    add(conn, "EARLY", 90)
    add(conn, "FAV", 30, source="FAVOURITE", failed="separation")
    add(conn, "OLD", 30, age=50)
    add(conn, "STUB", 30, stub=1)
    add(conn, "GONE", -1)
    assert locker.lock_due(conn) == ["DUE"]
    assert conn.execute("SELECT price_taken FROM trial_ticket WHERE ticket_id = 'DUE'").fetchone() == (3.4,)
    assert locker.lock_due(conn) == []
    assert views.verify_chain(conn)["status"] == "VERIFIED"


def test_closing_price_is_the_last_quote_between_lock_and_jump(conn):
    add(conn, "DUE", 30)
    locker.lock_due(conn)
    after = datetime.now(timezone.utc) + timedelta(minutes=31)
    assert locker.close_due(conn, after) == []  # no later quote: nothing is invented
    for minutes, price in ((10, 3.2), (20, 3.1), (40, 9.9)):
        stamp = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime(FMT)
        conn.execute("INSERT INTO quote_history (market_id, runner, price, fetched_at_utc) VALUES ('MDUE', 'Runner', ?, ?)", (price, stamp))
    conn.commit()
    assert locker.close_due(conn, after) == ["DUE"]
    assert conn.execute("SELECT closing_price FROM trial_ticket").fetchone() == (3.1,)
    assert views.verify_chain(conn)["status"] == "VERIFIED"


def test_two_set_times(conn):
    assert locker.SLOTS == ("09:00", "17:30")
    nine_am = datetime(2027, 1, 2, 1, 5, tzinfo=timezone.utc)  # 09:05 in Perth
    assert locker.due_kind(conn, nine_am) == "cycle"
    conn.execute("UPDATE quote_governor SET last_poll_epoch = ? WHERE id = 1", (nine_am.timestamp(),))
    conn.commit()
    assert locker.due_kind(conn, nine_am + timedelta(minutes=5)) is None
    assert locker.due_kind(conn, nine_am + timedelta(hours=1)) is None
    assert conn.execute("SELECT daily_budget FROM quote_governor").fetchone() == (2,)


def test_saved_record_stops_at_the_lock_and_says_when_it_is_late(conn):
    add(conn, "DUE", 30)
    locker.lock_due(conn)
    now = datetime.now(timezone.utc)
    for minutes, price in ((-5, 3.4), (10, 9.9)):
        conn.execute("INSERT INTO quote_history (market_id, runner, price, fetched_at_utc) VALUES ('MDUE', 'Runner', ?, ?)",
                     (price, (now + timedelta(minutes=minutes)).strftime(FMT)))
    conn.commit()
    assert evidence.capture(conn, now + timedelta(minutes=15)) == 1
    body = json.loads(conn.execute("SELECT body FROM lock_evidence").fetchone()[0])
    assert body["prices"]["Runner"][0] == 3.4
    assert body["late"] is True
