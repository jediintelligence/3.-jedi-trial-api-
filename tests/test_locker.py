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


def test_nine_set_times_and_three_targeted(conn):
    assert len(locker.SLOTS) == 9 and locker.TARGETED_A_DAY == 3
    nine_am = datetime(2027, 1, 2, 1, 5, tzinfo=timezone.utc)  # 09:05 in Perth
    assert locker.due_kind(conn, nine_am) == "cycle"
    conn.execute("UPDATE quote_governor SET last_poll_epoch = ? WHERE id = 1", (nine_am.timestamp(),))
    conn.commit()
    assert locker.due_kind(conn, nine_am + timedelta(minutes=5)) is None
    assert locker.due_kind(conn, nine_am + timedelta(hours=4, minutes=15)) is None  # between set times
    assert conn.execute("SELECT daily_budget FROM quote_governor").fetchone() == (12,)


def test_a_locked_pick_gets_a_fetch_two_minutes_out_three_times_a_day(conn):
    add(conn, "SOON", 2)
    now = datetime.now(timezone.utc)
    assert not locker.targeted_due(conn, now)  # not locked
    conn.execute("UPDATE trial_ticket SET chain_seq = 1")
    conn.commit()
    assert locker.targeted_due(conn, now)
    for n in range(3):
        locker.log_fetch(conn, "targeted", now + timedelta(seconds=n))
    assert not locker.targeted_due(conn, now)
