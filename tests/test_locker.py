from datetime import datetime, timedelta, timezone

import pytest

import db
import locker
import views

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
        conn.execute("INSERT INTO quote_history VALUES ('MDUE', 'Runner', ?, ?)", (price, stamp))
    conn.commit()
    assert locker.close_due(conn, after) == ["DUE"]
    assert conn.execute("SELECT closing_price FROM trial_ticket").fetchone() == (3.1,)
    assert views.verify_chain(conn)["status"] == "VERIFIED"


def test_pacing_holds_the_budget_until_a_jump_is_near(conn):
    now = datetime.now(timezone.utc)
    conn.execute("UPDATE quote_governor SET last_poll_epoch = ? WHERE id = 1", (now.timestamp() - 40 * 60,))
    conn.commit()
    assert locker.paced(conn, now) is True
    add(conn, "SOON", 45)
    assert locker.paced(conn, now) is False
    assert locker.paced(conn, now + timedelta(hours=3)) is False
