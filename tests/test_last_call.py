from datetime import datetime, timedelta
from backend import last_call
from tests.test_locker import add, conn  # noqa: F401
import locker


def card(conn):
    row = conn.execute("SELECT t.market_id, t.selection, t.lock_time_utc, m.event_start_utc FROM trial_ticket t "
                       "JOIN market m ON m.market_id = t.market_id").fetchone()
    return dict(zip(("market_id", "selection", "lock_time_utc", "event_start_utc"), row))


def test_a_late_scratching_pulls_the_pick_and_leaves_the_lock_alone(conn):  # noqa: F811
    add(conn, "DUE", 30)
    locker.lock_due(conn)
    assert last_call.pulled(conn, card(conn)) is None
    before = conn.execute("SELECT lock_hash FROM trial_ticket").fetchone()
    later = (datetime.fromisoformat(card(conn)["event_start_utc"]) - timedelta(seconds=1)).strftime(locker.UTC_FORMAT)
    conn.execute("INSERT INTO scratching VALUES ('MDUE', 'Runner', ?, ?, 8, 7, 'test')", (later, later))
    assert last_call.pulled(conn, card(conn)) == "Scratched after it locked."
    assert conn.execute("SELECT lock_hash FROM trial_ticket").fetchone() == before
    assert last_call.outcomes(conn)[0]["result"] == "VOID"
