import json
from datetime import datetime, timedelta, timezone

import pytest

import db
from app import app
from backend import coach, dispatch, providers, sheets, store, telemetry, upgrade
from backend.plugins import registry

LATER = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
NAMES = [n for p in providers.FREE for n in providers.FREE[p]["env"]]
OPERATOR = db.operator_id(db.OPERATORS[0]["name"])


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    """Its own database file, so nothing here reaches the other tests."""
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "ai.sqlite"))
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    db.init_db()
    dispatch.reset()
    registry.reset()


def market(market_id="ai-1", sport="AFL"):
    def add(conn):
        conn.execute("INSERT OR IGNORE INTO market (market_id, sport, market_type, event_start_utc) "
                     "VALUES (?,?,'MATCH',?)", (market_id, sport, LATER))
        conn.execute("INSERT OR IGNORE INTO trial_ticket (ticket_id, market_id, market_type, operator_id, "
                     "selection, stake, selection_source) VALUES (?,?,'MATCH',?,'Home',1,'FUSION')",
                     (f"t-{market_id}", market_id, OPERATOR))
        conn.execute("INSERT OR IGNORE INTO field_snapshot VALUES (?,?,2,?)",
                     (market_id, "2026-01-01T00:00:00Z", json.dumps({"1": "Home", "2": "Away"})))
        for number, runner in ((1, "Home"), (2, "Away")):
            conn.execute("INSERT OR IGNORE INTO runner (market_id, selection_id, saddlecloth, name, form, form_record) "
                         "VALUES (?,?,?,?,'11','{}')", (market_id, number, number, runner))
        for runner, price in (("Home", 1.8), ("Away", 2.1)):
            conn.execute("INSERT OR IGNORE INTO quote_history (market_id, runner, price, fetched_at_utc) VALUES (?,?,?,?)", (market_id, runner, price, LATER))
    store.run(add)


def keys(monkeypatch, rpd=100):
    for name in NAMES:
        monkeypatch.setenv(name, "x" * 20)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for provider in providers.FREE:
        model = "m:free" if provider == "openrouter" else "m"
        store.run(lambda c: c.execute("INSERT INTO provider_limit VALUES (?,?,?,?,?)",
                                      (provider, model, 50, rpd, now)))


def answer(*names):
    return json.dumps({"agents": {n: {"probabilities": {"Home": 0.6, "Away": 0.4}, "veto": [], "note": "ok"}
                                  for n in names}})


def fake(monkeypatch, fail=()):
    calls = []

    def call(provider, model, system, user):
        calls.append(provider)
        if provider in fail:
            raise providers.Failed(429)
        names = [w.split(":")[0] for w in system.split("Agent ")[1:]]
        return answer(*names), 10

    monkeypatch.setattr(providers, "call", call)
    return calls


def sources():
    return {r[0]: r[1] for r in store.run(lambda c: c.execute("SELECT agent, source FROM agent_read").fetchall())}


def test_roster_and_sheets():
    assert len(sheets.BASE) == 23 and len(sheets.SPORTS) == 9
    with pytest.raises(TypeError):
        sheets.BASE["COACH"]["name"] = "x"
    with pytest.raises(PermissionError):
        registry.run("get_ledger_row", "ai-1", ["get_live_odds"])


def test_every_provider_dead_still_reads_every_sport(monkeypatch):
    """Item 26, first half: no keys, rules only."""
    monkeypatch.setattr(providers, "call", lambda *a: pytest.fail("no call may be made"))
    for number, sport in enumerate(sheets.SPORTS):
        market(f"ai-{number}", sport)
        dispatch.run_market(f"ai-{number}", sport, "c1")
    assert len(sheets.SPORTS) == 9 and set(sources().values()) == {"rules"}
    assert app.test_client().get("/health").status_code == 200


def test_forced_429_advances_the_chain(monkeypatch):
    """Item 26, second half. One call per agent, so each is its own answer."""
    keys(monkeypatch)
    calls = fake(monkeypatch, fail={"groq"})
    market()
    dispatch.run_market("ai-1", "AFL", "c1")
    assert calls == ["groq", "cloudflare", "cloudflare"]  # groq rests after its refusal; form and set-up only
    dispatch.run_market("ai-1", "AFL", "c1")  # inside the cache window: no call
    assert len(calls) == 3


def test_all_refusing_falls_back_to_rules(monkeypatch):
    keys(monkeypatch)
    calls = fake(monkeypatch, fail=set(providers.FREE))
    market()
    dispatch.run_market("ai-1", "AFL", "c1")
    assert len(calls) == 4 and sources()["AFL_FORM"] == "rules"


def test_caps(monkeypatch):
    keys(monkeypatch, rpd=10)
    calls = fake(monkeypatch)
    for number in range(40):
        market(f"ai-{number}")
        dispatch.run_market(f"ai-{number}", "AFL", "c")
    assert len(calls) == 32  # each provider leaves every chain at 80% of its own limit
    with app.test_request_context():
        assert store.run(dispatch.throttled)


def test_old_limits_fall_to_a_fifth_and_are_flagged(monkeypatch):
    keys(monkeypatch, rpd=100)
    store.run(lambda c: c.execute("UPDATE provider_limit SET measured_at_utc = '2026-01-01T00:00:00Z'"))
    now = datetime.now(timezone.utc)
    usable, _, limit = store.run(lambda c: dispatch.state(c, "groq", now))
    assert usable and limit["stale"] and limit["rpd"] == 20 and limit["rpm"] == 10
    assert "STALE LIMITS" in store.run(telemetry.export)


def test_a_change_that_cannot_be_scored_waits_for_the_owner():
    for agent, field, value in (("PRICE", "guiding_method", "New."), ("TB_FORM", "weight", 0.5)):
        made = store.run(lambda c: upgrade.propose(c, agent, field, value, "test"))
        assert store.run(lambda c: c.execute("SELECT status FROM agent_proposal WHERE proposal_id = ?",
                                             (made,)).fetchone()[0]) == "PENDING MANUAL"
        promote = agent == "TB_FORM"
        store.run(lambda c: upgrade.decide_by_hand(c, made, promote, "M-owner"))
        row = store.run(lambda c: c.execute("SELECT version, decision FROM agent_version WHERE agent = ? "
                                            "AND current = 1", (agent,)).fetchone())
        assert row[0] == (2 if promote else 1) and ("Promoted" if promote else "Binned") in row[1]
    waiting = store.run(lambda c: upgrade.propose(c, "WEATHER", "guiding_method", "New.", "test"))
    assert upgrade.score(datetime.now(timezone.utc) + timedelta(days=30)) == [("WEATHER", "PENDING MANUAL")]
    assert waiting


def test_one_short_priced_miss_outranks_three_long_ones():
    assert coach.miss_cost(1.0, 1.2) > 3 * coach.miss_cost(1.0, 9.0)


def test_no_measured_limit_no_call(monkeypatch):
    for name in NAMES:
        monkeypatch.setenv(name, "x" * 20)
    calls = fake(monkeypatch)
    market()
    dispatch.run_market("ai-1", "AFL", "c1")
    assert calls == []
    with pytest.raises(ValueError):
        providers.check_limits("openrouter", "paid-model", 1, 1)
    with pytest.raises(ValueError):
        providers.check_limits("openai", "x", 1, 1)


def test_a_bad_answer_is_not_used(monkeypatch):
    keys(monkeypatch)
    monkeypatch.setattr(providers, "call",
                        lambda *a: ('{"agents": {"AFL_FORM": {"probabilities": {"Nobody": 2}}}}', 1))
    market()
    dispatch.run_market("ai-1", "AFL", "c1")
    assert sources()["AFL_FORM"] == "rules"


def settle(ticket, outcome):
    def add(conn):
        conn.execute("UPDATE market SET event_start_utc = '2026-01-01T00:00:00Z' WHERE market_id LIKE 'ai-%'")
        conn.execute("INSERT INTO trial_result (result_id, ticket_id, market_type, outcome, official_source_url, "
                     "entered_by, entered_at_utc, confirm_status, settlement_hash) "
                     "VALUES (?,?,'MATCH',?,'u','m','2026-01-01T00:00:00Z','UNCONFIRMED','h')",
                     (f"r-{ticket}", ticket, outcome))
    store.run(add)


def test_the_change_that_scores_better_is_the_only_one_promoted():
    made = store.run(lambda c: upgrade.propose(c, "AFL_FORM", "guiding_method", "New method.", "test"))
    assert store.run(lambda c: sheets.current(c, "AFL_FORM"))["version"] == 1
    assert upgrade.score(datetime.now(timezone.utc) + timedelta(days=30)) == [("AFL_FORM", "PENDING MANUAL")]  # no sample: never promoted
    with pytest.raises(ValueError):
        store.run(lambda c: upgrade.propose(c, "AFL_FORM", "name", "X", "test"))
    assert made
    version = store.run(lambda c: sheets.new_version(c, "AFL_FORM", "guiding_method", "New.", "t", LATER))
    assert version == 2 and store.run(lambda c: sheets.revert(c, "AFL_FORM")) == 1


def test_members_read_only():
    client = app.test_client()
    assert client.get("/agents/data").status_code == 401
    token = client.post("/join", json={"device": "d-ai"}).get_json().get("token")
    if token:
        head = {"Authorization": f"Bearer {token}"}
        assert client.get("/agents/data", headers=head).status_code == 200
        assert client.post("/agents/data/COACH", json={"action": "revert"}, headers=head).status_code == 403
        assert client.post("/agents/providers", json={}, headers=head).status_code == 403


def test_coach_writes_one_note_per_wrong_pick_and_flags_repeats(monkeypatch):
    market("ai-1")
    market("ai-2")
    store.run(lambda c: c.execute("UPDATE trial_ticket SET chain_seq = CASE ticket_id WHEN 't-ai-1' THEN 1 "
                                  "ELSE 2 END, gates_flags = 'skeptic'"))
    settle("t-ai-1", "LOSS")
    assert coach.daily() == 0  # not until the last one is settled
    settle("t-ai-2", "LOSS")
    assert coach.daily() == 2 and coach.daily() == 0
    notes = store.run(coach.notes)
    assert {n["ticket_id"] for n in notes} == {"t-ai-1", "t-ai-2"} and all(n["structural"] for n in notes)
    assert all(n["provisional"] for n in notes)  # two results teach nothing yet
    assert coach.weekly() == ["AFL_FORM"] and coach.weekly() == []
    assert store.run(lambda c: sheets.current(c, "AFL_FORM"))["version"] == 1  # it only proposes


def test_a_benched_agent_is_not_read_and_a_racing_ai_cannot_be_given_prices():
    store.run(lambda c: sheets.bench(c, "PRICE", True, "2026-12-28T00:00:00Z"))
    assert "PRICE" not in dispatch.run_market("ai-bench", "AFL", "c1", call=False)
    store.run(lambda c: sheets.bench(c, "PRICE", False, "2026-12-28T00:01:00Z"))
    assert "PRICE" in dispatch.run_market("ai-bench", "AFL", "c2", call=False)
    with pytest.raises(ValueError):
        store.run(lambda c: upgrade.propose(c, "TB_FORM", "plugins", ["get_live_odds"], "test"))


def test_a_model_is_not_asked_when_there_is_nothing_to_read(monkeypatch):
    keys(monkeypatch)
    calls = fake(monkeypatch)
    market()
    store.run(lambda c: c.execute("DELETE FROM runner"))
    dispatch.run_market("ai-1", "AFL", "c1")
    assert calls == []


def test_the_skeptic_is_told_the_pick_and_shown_no_price(monkeypatch):
    keys(monkeypatch)
    seen = []
    monkeypatch.setattr(providers, "call", lambda p, m, s, u: seen.append(u) or (answer("SKEPTIC"), 10))
    market()
    dispatch.run_skeptic("ai-1", "c1", pick="Home")
    assert '"pick": "Home"' in seen[0] and "price" not in seen[0] and "get_live_odds" not in seen[0]


def test_no_price_reaches_any_model_in_any_sport(monkeypatch):
    keys(monkeypatch, rpd=1000)
    seen = []
    monkeypatch.setattr(providers, "call", lambda p, m, s, u: seen.append(u) or (None, 0))
    for number, sport in enumerate(sheets.SPORTS):
        market(f"p-{number}", sport)
        dispatch.run_market(f"p-{number}", sport, "c1")
        dispatch.run_skeptic(f"p-{number}", "c1", pick="Home")
    assert seen and not any(w in u for u in seen for w in ("price", "get_live_odds", "1.8", "2.1"))


def test_nothing_goes_out_on_any_path_without_permission(monkeypatch):
    keys(monkeypatch)
    calls = fake(monkeypatch)
    monkeypatch.delenv("AI_DATA_PERMITTED", raising=False)
    assert dispatch.ask("COACH", "coach", ("groq",), "s", "u", str) == (None, "rules", "rules") and calls == []


def test_the_self_test_sends_only_a_made_up_race_and_needs_no_permission(monkeypatch):
    keys(monkeypatch)
    monkeypatch.delenv("AI_DATA_PERMITTED", raising=False)
    seen = []

    def reply(provider, model, system, user):
        seen.append(user)
        providers.last.model = "model-a"
        return '{"pick": "Paper Lantern", "reason": "Best recent finishes."}', 40

    monkeypatch.setattr(providers, "call", reply)
    found = dispatch.self_test("groq")
    assert found["ok"] and seen == [dispatch.TEST_RACE]


def test_a_model_that_changes_is_reported(monkeypatch):
    keys(monkeypatch)
    names = iter(["model-a", "model-b"])

    def reply(provider, model, system, user):
        providers.last.model = next(names)
        return '{"pick": "Paper Lantern"}', 1

    monkeypatch.setattr(providers, "call", reply)
    dispatch.self_test("groq")
    dispatch.self_test("groq")
    changed = store.run(telemetry.engine_health)["changed"]
    assert changed[0]["answered_as"] == ["model-a", "model-b"]


def test_afl_plugin_boundary():
    for tool in dispatch.PRICED:
        with pytest.raises(ValueError):
            store.run(lambda c: upgrade.propose(c, "AFL_FORM", "plugins", [tool], "test"))


def test_shadow_does_not_ask_again_for_a_race_already_read(tmp_path, monkeypatch):
    """A challenger is read once per race; later fetch cycles must not spend calls on it."""
    import json
    import db
    from backend import dispatch, store, upgrade
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "shadow.sqlite"))
    db.init_db()
    store.run(lambda c: c.execute(
        "INSERT INTO agent_proposal (proposal_id, agent, field, value, reason, status, made_at_utc) "
        "VALUES ('P','TB_FORM','plugins','[]','test','SHADOW','2026-12-29T00:00:00Z')"))
    store.run(lambda c: c.execute(
        "INSERT INTO shadow_read (proposal_id, market_id, incumbent, challenger, read_at_utc) "
        "VALUES ('P','M','{}','{}','2026-12-29T00:00:00Z')"))
    asked = []
    monkeypatch.setattr(dispatch, "ask", lambda *a, **k: asked.append(a) or (None, None, None))
    monkeypatch.setattr(dispatch, "used_today", lambda c, now: 0)
    upgrade.shadow({"TB_FORM": {}}, ["TB_FORM"], {"TB_FORM": {}}, ["x"], "M", "c1")
    assert asked == []


def test_a_name_without_its_box_number_is_the_same_dog():
    from backend import dispatch
    text = '{"agents": {"GRY_FORM": {"probabilities": {"Fast Jet": 0.6, "2. Slow Coach": 0.4}, "veto": ["Slow Coach"], "note": ""}}}'
    found = dispatch.reads_parser(["GRY_FORM"], {"1. Fast Jet", "2. Slow Coach"})(text)["GRY_FORM"]
    assert found["probabilities"] == {"1. Fast Jet": 0.6, "2. Slow Coach": 0.4} and found["veto"] == ["2. Slow Coach"]
    assert dispatch.reads_parser(["GRY_FORM"], {"1. Fast Jet"})(text) is None


def test_requests_fit_what_each_provider_needs(monkeypatch):
    from backend import providers
    sent = {}
    for name in ("PROVIDER_CLOUDFLARE_KEY", "PROVIDER_CLOUDFLARE_ACCOUNT", "PROVIDER_GEMINI_KEY"):
        monkeypatch.setenv(name, "x")

    def post(url, headers, body):
        sent["body"] = body
        return {"choices": [{"message": {"content": "{}"}}], "candidates": [{"content": {"parts": [{"text": "{}"}]}}]}
    providers.call("cloudflare", "m", "s", "u", post)
    assert sent["body"]["max_tokens"] >= 2000
    providers.call("gemini", "m", "s", "u", post)
    assert sent["body"]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert providers.Failed("ERROR", 403).refused and not providers.Failed("ERROR", 503).refused


def test_a_scratched_horse_is_not_shown_to_a_model():
    from backend import dispatch
    data = {"get_runner_profile": {"available": True, "runners": [{"name": "Fast Jet"}, {"name": "Gone Horse"}]},
            "get_scratchings": {"available": True, "scratched": [{"runner": "Gone Horse"}]}}
    sent = dispatch.still_in(data, {"4. Fast Jet"})
    assert sent["get_runner_profile"]["runners"] == [{"name": "Fast Jet"}]
    assert sent["get_scratchings"] == data["get_scratchings"]


def test_a_provider_that_is_down_costs_the_skeptic_neither_its_answer_nor_its_day(monkeypatch):
    keys(monkeypatch)
    calls = []

    def call(provider, model, system, user):
        calls.append(provider)
        if provider == "groq":
            raise providers.Failed("ERROR", 503)
        return answer("SKEPTIC"), 10
    monkeypatch.setattr(providers, "call", call)
    monkeypatch.setattr(dispatch, "SKEPTIC_CAP", 2)
    for number in range(3):
        market(f"s-{number}")
        dispatch.run_skeptic(f"s-{number}", "c1", pick="Home")
    # Two tries, then groq rests; the two failures do not use up the day's two opinions.
    assert calls == ["groq", "groq", "cloudflare", "cloudflare"]


def test_a_busy_minute_goes_to_the_next_provider_instead_of_being_refused(monkeypatch):
    keys(monkeypatch)
    calls = fake(monkeypatch)
    monkeypatch.setenv("AI_DATA_PERMITTED", "1")
    when = datetime.now(timezone.utc)
    clock = {"now": when}
    monkeypatch.setattr(dispatch, "_clock", lambda: clock["now"])
    ask = lambda n: dispatch.ask("A", "skeptic", ("groq", "cloudflare"), "Agent A: x", f"{n}" + "y" * 9000, lambda t: t, f"m{n}")[1]
    monkeypatch.setattr(providers, "call", lambda provider, *_: (calls.append(provider), ("fine", 3500))[1])
    assert [ask(n) for n in range(3)] == ["groq", "groq", "cloudflare"]  # a third would pass 8,000 tokens
    assert store.run(lambda c: c.execute("SELECT COUNT(*) FROM agent_call WHERE status <> 'OK'").fetchone()[0]) == 0
    clock["now"] = when + timedelta(seconds=61)
    assert ask(9) == "groq"
