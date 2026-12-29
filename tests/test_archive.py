from backend import archive
from tests.test_locker import add, conn  # noqa: F401
import locker


def test_capture_retries_preserve_original_and_later_results(conn):
    add(conn, "ARCH", 25)
    archive.capture(conn)
    assert archive.counts(conn)["picks"] == 0
    locker.lock_due(conn)
    archive.capture(conn)
    assert archive.counts(conn)["picks"] == 1
    assert conn.execute("SELECT price FROM paper_pick").fetchone()[0] == 3.4
    conn.execute("INSERT INTO race_result VALUES ('MARCH','Runner','LOSER','2099-01-01T00:00:00Z')")
    archive.capture(conn)
    archive.capture(conn)
    assert archive.counts(conn)["resulted"] == 1
    assert conn.execute("SELECT outcome FROM paper_outcome").fetchall() == [("LOSER",)]
