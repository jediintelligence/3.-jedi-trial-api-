from backend import intel, sheets


def test_every_agent_has_a_goal_and_research_list():
    for name in sheets.BASE:
        found = intel.charter(name)
        assert found and found["goal"] and found["finds"] and found["research"], name
        assert intel.briefing(name).startswith("Goal: ")
    assert set(sheets.BASE) <= set(intel.names())


def test_achievements_come_only_from_scored_races():
    assert not any(a["done"] for a in intel.achievements(None))
    done = [a["done"] for a in intel.achievements({"races": 100, "won": 20.0, "favourite_won": 30.0})]
    assert done == [True, True, True, False]


def test_results_reach_the_paper_bank_the_coach_and_the_scorecard(monkeypatch, tmp_path):
    import db
    from backend import coach, store
    from tests.test_evidence import Exchange, race, record, stamp

    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "intel.sqlite"))
    db.init_db()
    race()
    assert record(Exchange()) == 1
    legs = [{"runner": "Bravo", "after": stamp(-120)}, {"runner": "Alpha", "market_id": "1.1", "after": stamp(-120)},
            {"runner": "Nobody", "after": stamp(-120)}]
    assert store.run(lambda c: intel.leg_results(c, legs)) == ["won", "lost", None]
    assert store.run(intel.performance)["TB_FORM"] == {"races": 1, "won": 100.0, "favourite_won": 0.0}
    assert coach.from_exchange() == 0  # no locked pick here
    assert store.run(intel.pipeline)[3]["figure"] == 0


def test_coach_learns_from_an_exchange_loss_once(monkeypatch, tmp_path):
    import db
    from backend import coach, store
    from tests.test_ai_engine import market

    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "coach.sqlite"))
    db.init_db()
    market("ai-1")

    def lose(c):
        c.execute("UPDATE trial_ticket SET chain_seq = 1")
        pick = c.execute("SELECT selection FROM trial_ticket WHERE ticket_id = 't-ai-1'").fetchone()[0]
        for runner, status in ((pick, "LOSER"), ("Someone else", "WINNER")):
            c.execute("INSERT INTO race_result (market_id, runner, status, recorded_at_utc) VALUES ('ai-1',?,?,?)",
                      (runner, status, "2026-12-29T00:00:00Z"))
    store.run(lose)
    assert coach.from_exchange() == 1 and coach.from_exchange() == 0
    assert "not official" in store.run(coach.notes)[0]["note"]
    assert store.run(intel.pipeline)[4]["figure"] == 1


def test_paused_by_default_and_nothing_locks(monkeypatch):
    import locker
    from backend import intel
    monkeypatch.delenv("BETTING_PAUSED")
    assert intel.paused()
    assert locker.lock_due(None) == []


def test_every_sport_and_coach_has_known_plugins():
    from backend import intel
    found = intel.engine_map()
    assert {s["code"] for s in found["sports"]} == set(intel.SPORTS)
    assert all(s["plugins"] and s["coaches"] for s in found["sports"])
    assert "Coaches' orders" in intel.briefing("GRY_FORM")
    assert any("first split" in o for o in intel.orders("GRY_FORM"))
    assert not any("first split" in o for o in intel.orders("TB_FORM"))
