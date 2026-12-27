import json

import pytest

import db
import engine
import snapshot
from views import verify_chain

URL = "https://www.racingwa.com.au/results/1"


def build_chain(conn):
    """A locked, settled and confirmed ticket, then a second locked one. Made-up data."""
    with conn:
        conn.execute("INSERT INTO market (market_id, sport, market_type) VALUES ('DRILL','TB','MATCH')")
        for ticket in ("D1", "D2"):
            conn.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, "
                         "selection, stake) VALUES (?, 'DRILL', 'MATCH', 'betfair_au', 'Runner', 1.0)", (ticket,))
    engine.lock_ticket(conn, "D1", 2.5)
    engine.lock_ticket(conn, "D2", 3.0)
    engine.settle_ticket(conn, "R1", "D1", "WIN", URL, "one")
    engine.confirm_result(conn, "R1", "two")


def test_restore_to_an_isolated_path_verifies_the_chain(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "live.sqlite"))
    db.init_db()
    conn = db.connect()
    build_chain(conn)
    saved = json.loads(json.dumps(snapshot.take(conn)))
    conn.close()
    counts, chain = snapshot.restore(saved, str(tmp_path / "drill.sqlite"))
    assert counts["trial_ticket"] == 2 and counts["trial_result"] == 1
    assert chain == saved["chain"] and chain["status"] == "VERIFIED"
    with pytest.raises(ValueError, match="already exists"):
        snapshot.restore(saved, str(tmp_path / "live.sqlite"))
    saved["tables"]["trial_ticket"][0]["selection"] = "Changed"
    assert snapshot.restore(saved, str(tmp_path / "tampered.sqlite"))[1]["status"] == "BROKEN"
