"""Venice's wiring: agents feed the pick, the skeptic can stop it, failures cost nothing."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import db
import engine
import fetcher
import locker
from backend import dispatch, markets, providers, rules, store
from backend.plugins import registry

NOW = datetime.now(timezone.utc).replace(microsecond=0)
START = (NOW + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
RUNNERS = {11: "Gold Glove", 12: "Second Wind", 13: "Third Light", 14: "Fourth Gate"}
BACKS = {11: 2.6, 12: 3.4, 13: 6.0, 14: 8.0}


def http(url, headers, data):
    if url == fetcher.LOGIN_URL:
        return 200, {"status": "SUCCESS", "token": "t"}
    if "Catalogue" in url:
        return 200, [{"marketId": "9.1", "marketName": "R3 1200m Mdn", "marketStartTime": START,
                      "eventType": {"id": "7"}, "event": {"venue": "Ascot", "timezone": "Australia/Perth"},
                      "runners": [{"selectionId": i, "runnerName": n, "metadata": {
                          "STALL_DRAW": str(i - 10), "WEIGHT_VALUE": str(55 + i - 11), "JOCKEY_NAME": "J",
                          "FORM": "1" * (15 - i) + "8" * (i - 11)}} for i, n in RUNNERS.items()]}]
    return 200, [{"marketId": "9.1", "status": "OPEN", "inplay": False, "runners": [
        {"selectionId": i, "status": "ACTIVE", "ex": {"availableToBack": [{"price": p, "size": 50}],
                                                      "availableToLay": [{"price": p + 0.1, "size": 50}]}}
        for i, p in BACKS.items() if i in RUNNERS]}]


@pytest.fixture(autouse=True)
def own_database(monkeypatch, tmp_path):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "w.sqlite"))
    for p in providers.FREE:
        for name in providers.FREE[p]["env"]:
            monkeypatch.setenv(name, "x" * 20)
    db.init_db()
    monkeypatch.setattr(markets, "BOOK_RANGE", (0.5, 1.5))  # this made-up book is short of 100%
    monkeypatch.setattr(markets, "PRICE_PULL_GAP_MINUTES", 0)
    monkeypatch.setattr(markets, "PULL_LEAD_MINUTES", 10**6)
    dispatch.reset()
    registry.reset()
    now = engine.now_utc()
    for p in providers.FREE:
        store.run(lambda c: c.execute("INSERT INTO provider_limit VALUES (?,?,?,?,?)", (p, "m:free", 50, 200, now)))


def stand_in(veto=False):
    """An AI that rates the favourite well ahead. Stands in for a real provider."""
    def call(provider, model, system, user):
        names = [w.split(":")[0] for w in system.split("Agent ")[1:]]
        probs = {"Gold Glove": 0.44, "Second Wind": 0.28, "Third Light": 0.16, "Fourth Gate": 0.12}
        out = {n: {"probabilities": probs, "veto": [], "note": "ok"} for n in names}
        if names == ["SKEPTIC"]:
            out["SKEPTIC"] = {"probabilities": {}, "veto": ["Gold Glove"] if veto else [],
                              "note": "Drawn to be trapped wide."}
        return json.dumps({"agents": out}), 100
    return call


def fetch(epoch=None):
    conn = db.connect()
    try:
        ok, message = fetcher.run(conn, fetcher.Betfair("k", "u", "p", http=http), now=NOW,
                                  now_epoch=epoch or NOW.timestamp())
        assert ok, message
        fetcher.price(conn, fetcher.Betfair("k", "u", "p", http=http), now=NOW)
    finally:
        conn.close()
    assert ok, message
    return store.run(lambda c: store.rows(c, "SELECT * FROM trial_ticket"))[0]


def test_a_ticket_carries_who_contributed(monkeypatch):
    monkeypatch.setattr(providers, "call", stand_in())
    ticket = fetch()
    by = {a["agent"]: a for a in json.loads(ticket["agents"])}
    assert {"TB_FORM", "TB_STRUCTURE", "SKEPTIC"} <= set(by) and "PRICE" not in by
    assert by["TB_FORM"]["provider"] == "rules" and by["TB_FORM"]["version"] == 1  # the rules give the numbers
    signal = store.run(lambda c: store.rows(c, "SELECT * FROM signal WHERE feature = 'TB_FORM.win_prob'"))
    assert signal[0]["call_id"] == by["TB_FORM"]["call_id"] == "rules"
    second = store.run(lambda c: store.rows(c, "SELECT * FROM signal WHERE feature = 'TB_FORM.ai_prob'"))
    assert second  # the model's view is kept beside it


def test_the_sport_agents_are_not_shown_prices(monkeypatch):
    seen = []
    inner = stand_in()
    monkeypatch.setattr(providers, "call", lambda p, m, s, u: seen.append((s, u)) or inner(p, m, s, u))
    fetch()
    sport = [x for x in seen if "SKEPTIC" not in x[0]]
    assert len(sport) == 4 and all(s.count("Agent ") == 1 for s, _ in sport)
    assert all("get_live_odds" not in u for _, u in sport)
    # typed notes reach the scratchings agent only, never the racing specialists
    assert all("get_news_window" not in u for s, u in sport if "Agent TB_" in s)


def test_a_skeptic_veto_blocks_the_lock_with_its_reason(monkeypatch):
    monkeypatch.setattr(providers, "call", stand_in(veto=True))
    ticket = fetch()
    assert ticket["selection_source"] != "FUSION" and "skeptic_veto" in ticket["gates_failed"]
    assert "Drawn to be trapped wide." in ticket["veto_reason"] and ticket["chain_seq"] is None
    store.run(lambda c: c.execute("UPDATE trial_ticket SET selection = 'Gold Glove', gates_failed = '', "
                                  "selection_source = 'FUSION'"))
    conn = db.connect()
    assert locker.lock_due(conn) == []  # even if the row said it could
    conn.close()


def test_every_agent_failing_never_blocks_the_cycle(monkeypatch):
    def broken(*args):
        raise RuntimeError("agent down")

    monkeypatch.setattr(providers, "call", broken)
    monkeypatch.setattr(rules, "read", broken)
    ticket = fetch()
    assert json.loads(ticket["agents"]) == [] and ticket["selection"]
    assert store.run(lambda c: c.execute("SELECT COUNT(*) FROM signal").fetchone()[0]) == 0


def test_a_runner_gone_since_the_last_fetch_is_a_scratching(monkeypatch):
    monkeypatch.setattr(providers, "call", stand_in())
    fetch()
    monkeypatch.delitem(RUNNERS, 14)
    registry.reset()
    conn = db.connect()
    fetcher.price(conn, fetcher.Betfair("k", "u", "p", http=http), now=NOW + timedelta(minutes=1))
    conn.close()
    row = store.run(lambda c: store.rows(c, "SELECT * FROM scratching"))[0]
    assert (row["runner"], row["count_before"], row["count_after"]) == ("Fourth Gate", 4, 3)
    assert row["source"] == "betfair listMarketBook" and row["detected_at_utc"] > row["previous_at_utc"]
