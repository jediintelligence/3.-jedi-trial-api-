from datetime import datetime, timezone

import pytest

import app as app_module
import db
import engine
from operators import BY_ID
from views import SHELL_FILES, verify_chain

API = ["/status", "/cards", "/ledger", "/self-test", "/operators", "/version"]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("TEST_TOKEN_1", f"unit-one:{datetime.now(timezone.utc).isoformat()}")
    app_module._hits.clear()
    return app_module.app.test_client()


@pytest.mark.parametrize("path", ["/"] + [f"/{n}" for n in SHELL_FILES])
def test_shell_is_public(client, path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("path", API + ["/cards/x"])
def test_data_needs_token(client, path):
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("path", API)
def test_data_with_token(client, path):
    assert client.get(path, headers={"Authorization": "Bearer unit-one"}).status_code == 200


def test_unknown_card_and_other_files(client):
    auth = {"Authorization": "Bearer unit-one"}
    assert client.get("/cards/nope", headers=auth).status_code == 404
    assert client.get("/app.py").status_code == 401


def test_chain_detects_tampering(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "chain.sqlite"))
    db.init_db()
    conn = db.connect()
    assert verify_chain(conn)["status"] == "EMPTY"
    with conn:
        conn.execute("INSERT INTO market (market_id, sport, market_type) VALUES ('M','TB','MATCH')")
        conn.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, "
                     "selection, stake) VALUES ('T','M','MATCH','palmerbet','Horse',10)")
    engine.lock_ticket(conn, "T", 3.5)
    assert verify_chain(conn)["status"] == "VERIFIED"
    with conn:
        conn.execute("UPDATE trial_ticket SET price_taken = 9.0")
    assert verify_chain(conn)["status"] == "BROKEN"
    conn.close()


def test_unverified_operators_are_not_routable(client):
    ops = client.get("/operators", headers={"Authorization": "Bearer unit-one"}).get_json()["operators"]
    ops = [o for o in ops if o["operator_id"] in BY_ID]  # other tests add their own rows
    assert len(ops) == 9
    assert [o for o in ops if o["operator_id"] == "betr"][0]["routable"] is False
    for o in ops:
        assert o["routable"] == (o["health"] == "OK")
        assert bool(o["deep_link_template"]) == o["routable"]


def test_status_reports_new_prices_for_every_sport():
    import app
    import auth
    import db
    conn = db.connect()
    who = auth.join(conn, "s" * 20)
    with conn:
        conn.execute("INSERT OR IGNORE INTO market (market_id, sport, market_type) VALUES ('st.1','NBA','MATCH')")
        conn.execute("INSERT INTO quote_history (market_id, runner, price, fetched_at_utc) "
                     "VALUES ('st.1','Hawks',1.5,'2999-01-01T00:00:00Z')")
    held = app.app.test_client().get("/status", headers={"Authorization": "Bearer " + who["token"]}).get_json()
    with conn:
        conn.execute("DELETE FROM quote_history WHERE market_id = 'st.1'")
        conn.execute("DELETE FROM market WHERE market_id = 'st.1'")
    conn.close()
    assert held["last_price_utc"] == "2999-01-01T00:00:00Z"
