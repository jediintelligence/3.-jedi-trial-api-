import json
from datetime import datetime, timedelta, timezone

import pytest

import db
from backend import evidence, store, upgrade, sheets, upgrade

NOW = datetime.now(timezone.utc).replace(microsecond=0)
OPERATOR = db.operator_id(db.OPERATORS[0]["name"])


def stamp(minutes):
    return (NOW + timedelta(minutes=minutes)).strftime(evidence.FORMAT)


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "ev.sqlite"))
    db.init_db()


def race(market_id="1.1", start=-60):
    def add(c):
        c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc) VALUES (?,'TB','MATCH',?)",
                  (market_id, stamp(start)))
        evidence.keep_ids(c, market_id, {1: "Alpha", 2: "Bravo"})
        for runner, price in (("Alpha", 1.8), ("Bravo", 2.1)):
            c.execute("INSERT INTO quote_history (market_id, runner, price, fetched_at_utc) VALUES (?,?,?,?)",
                      (market_id, runner, price, stamp(start - 5)))
        for n, (runner, p) in enumerate((("Alpha", 0.3), ("Bravo", 0.7))):
            c.execute("INSERT INTO signal (signal_id, cycle, market_id, feature, runner, value, agent, version, "
                      "provider, call_id, at_utc) VALUES (?,?,?,?,?,?,?,1,'rules','rules',?)",
                      (f"{market_id}-{n}", "c", market_id, "TB_FORM.win_prob", runner, p, "TB_FORM", stamp(start - 5)))
    store.run(add)


class Exchange:
    def __init__(self):
        self.calls = []

    def call(self, method, payload):
        self.calls.append(method)
        return [{"marketId": m, "status": "CLOSED", "runners": [{"selectionId": 1, "status": "LOSER"},
                {"selectionId": 2, "status": "WINNER"}]} for m in payload["marketIds"]]


def record(client):
    conn = db.connect()
    try:
        return evidence.record_results(conn, client, NOW)
    finally:
        conn.close()


def test_winners_are_recorded_once_and_scored():
    race()
    client = Exchange()
    assert record(client) == 1 and record(client) == 0 and client.calls == ["listMarketBook"]
    board = store.run(evidence.scoreboard)
    rows = {r["name"]: r for r in board["same_races"]}
    assert board["recorded"] == 1
    assert rows["Sporting only"]["top_pick_won"] == 100.0 and rows["Market only"]["top_pick_won"] == 0.0
    assert rows["Sporting only"]["log_loss"] < rows["Blend in use"]["log_loss"] < rows["Market only"]["log_loss"]


def test_a_race_not_yet_run_is_not_asked_about():
    race(start=30)
    client = Exchange()
    assert record(client) == 0 and client.calls == []


def test_a_better_change_waits_for_the_owner():
    race()
    record(Exchange())
    made = store.run(lambda c: upgrade.propose(c, "TB_FORM", "guiding_method", "New.", "test"))

    def reads(c):
        c.execute("INSERT INTO shadow_read (proposal_id, market_id, incumbent, challenger, read_at_utc) "
                  "VALUES (?,?,?,?,?)", (made, "1.1", json.dumps({"probabilities": {"Alpha": .6, "Bravo": .4}}),
                                         json.dumps({"probabilities": {"Alpha": .4, "Bravo": .6}}), stamp(0)))
    store.run(reads)
    sample, old, new = store.run(lambda c: upgrade.results(c, made))
    assert sample == 1 and new < old
    assert upgrade.gain([(0.5, 0.2)] * 100)[1] > 0 > upgrade.gain([(0.5, 0.1), (0.1, 0.45)] * 50)[1]
    version = store.run(lambda c: c.execute("SELECT COUNT(*) FROM agent_version WHERE agent = 'TB_FORM'").fetchone()[0])
    upgrade.score(NOW + timedelta(days=30))
    assert store.run(lambda c: c.execute("SELECT COUNT(*) FROM agent_version WHERE agent = 'TB_FORM'").fetchone()[0]) == version


def test_the_verdict_says_what_it_does_not_know():
    race(start=30)
    store.run(lambda c: c.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, "
                                  "selection, stake, selection_source) VALUES ('t','1.1','MATCH',?,'Alpha',1,'FUSION')",
                                  (OPERATOR,)))
    said = store.run(lambda c: evidence.verdict(c, "t"))
    assert said["supporting"] and "30%" in said["against"][0]
    assert "No AI has read this race." in said["missing"]


def test_money_talk_is_cut_from_a_note_before_an_agent_reads_it():
    from backend.plugins import registry
    said = registry.MONEY.sub("[removed]", "Backed from $8 to 4.50, now favourite. Cast a shoe in barrier 3.")
    assert "8" not in said and "4.50" not in said and "favourite" not in said and "shoe in barrier 3" in said


def test_reports_build_from_stored_records_and_export():
    from backend import reports
    race()
    record(Exchange())
    race("1.2", start=30)
    store.run(lambda c: evidence.log_gates(c, "1.2", "Alpha", "band", "", stamp(0)))
    got = store.run(lambda c: reports.build(c, NOW))
    assert got["stopped"]["counts"] == [["band", 1]] and got["spread"] and got["calibration"]["fields"]
    assert got["disagreements"][0]["runner"] == "Bravo"
    assert "winner,1.1" in store.run(reports.export)


def test_an_ai_figure_from_nowhere_is_dropped():
    from backend import dispatch
    parse = dispatch.reads_parser(["TB_FORM"], {"A", "B"}, "draw 3 weight 57")
    said = parse(json.dumps({"agents": {"TB_FORM": {"probabilities": {"A": .9, "B": .9}, "veto": [], "note": "won 12 of 14"}}}))
    assert said["TB_FORM"]["probabilities"] == {} and said["TB_FORM"]["note"].startswith("Note dropped")


def test_reports_ask_the_database_the_same_few_times_however_many_races():
    from backend import reports

    class Counting:
        def __init__(self, conn):
            self.conn, self.asked = conn, 0

        def execute(self, *args):
            self.asked += 1
            return self.conn.execute(*args)

    def asked():
        conn = db.connect()
        counting = Counting(conn)
        reports.build(counting, NOW)
        evidence.scoreboard(counting)
        conn.close()
        return counting.asked

    race("1.1")
    record(Exchange())
    few = asked()
    for n in range(2, 30):
        race(f"1.{n}")
        race(f"2.{n}", start=30)
    record(Exchange())
    assert asked() <= few + 10 and asked() < 40


def test_a_locked_race_is_asked_about_before_a_newer_one():
    race("1.1", start=-300)
    race("1.2", start=-60)
    store.run(lambda c: c.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, "
                                  "stake, price_taken, chain_seq) VALUES ('T','1.1','MATCH','betfair_au','Bravo',1.0,2.1,1)"))
    assert store.run(lambda c: evidence.due(c, NOW)) == ["1.1", "1.2"]
    record(Exchange())
    held = store.run(evidence.scoreboard)
    assert held["locks"] == {"T": "WINNER"} and held["record"]["net_units"] == 1.1
    assert held["record"]["without_evidence"] == 1


def test_the_record_adds_dollars_at_each_locked_stake():
    race("1.1", start=-300)
    race("1.2", start=-60)
    for n, pick, stake, price in (("1", "Bravo", 3.0, 3.0), ("2", "Alpha", 1.0, 2.0)):
        store.run(lambda c: c.execute(
            "INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, price_taken, "
            "chain_seq) VALUES (?,?,'MATCH','betfair_au',?,?,?,?)", (n, f"1.{n}", pick, stake, price, int(n))))
    record(Exchange())
    found = store.run(evidence.scoreboard)["record"]
    assert found["staked_dollars"] == 4.0
    rate = float(store.run(lambda c: c.execute(
        "SELECT commission_rate FROM operator_registry WHERE operator_id = 'betfair_au'").fetchone()[0]))
    assert found["net_dollars"] == round(3 * 2 * (1 - rate) - 1, 2)


def test_a_dead_heat_splits_the_win():
    loss, brier, top = evidence.score({"A": 0.6, "B": 0.4}, ["A", "B"])
    assert top == 0.5 and round(brier, 3) == 0.02 and 0.7 < loss < 0.72


def test_a_scratched_runner_leaves_the_field():
    assert evidence.without({"A": 0.5, "B": 0.25, "C": 0.25}, {"A"}) == {"B": 0.5, "C": 0.5}


def test_ai_is_given_nothing_without_permission(monkeypatch):
    from backend import dispatch
    monkeypatch.delenv("AI_DATA_PERMITTED", raising=False)
    assert not dispatch.may_send()


def test_a_clearly_better_method_goes_live_by_itself_and_a_weight_waits(monkeypatch):
    db.init_db()
    ids = store.run(lambda c: [upgrade.propose(c, "TB_STRUCTURE", "guiding_method", "Better method.", "test"),
                               upgrade.propose(c, "HRN_FORM", "weight", 0.2, "test")])
    store.run(lambda c: c.execute("UPDATE agent_proposal SET status = 'SHADOW' WHERE proposal_id = ?", (ids[1],)))
    monkeypatch.setattr(upgrade, "paired", lambda c, i: [(0.5, 0.2)] * 100)
    done = dict(upgrade.score(NOW + timedelta(days=400)))
    assert done["TB_STRUCTURE"] == "PROMOTED" and done["HRN_FORM"] == "PENDING MANUAL"
    assert store.run(lambda c: sheets.current(c, "TB_STRUCTURE"))["guiding_method"] == "Better method."


def test_the_longest_waiting_is_asked_first_until_a_day_and_a_half():
    for market_id, start in (("1.1", -60), ("1.2", -600), ("1.3", -60 * 40)):
        race(market_id, start=start)
    assert store.run(lambda c: evidence.due(c, NOW)) == ["1.2", "1.1", "1.3"]


def test_a_race_called_off_is_kept_and_not_asked_again():
    race("1.1")

    class CalledOff(Exchange):
        def call(self, method, payload):
            return [{"marketId": "1.1", "status": "CLOSED", "runners": [
                {"selectionId": 1, "status": "REMOVED"}, {"selectionId": 2, "status": "REMOVED"}]}]

    assert record(CalledOff()) == 0  # no winner is claimed
    assert store.run(lambda c: evidence.due(c, NOW)) == []
    assert store.run(lambda c: evidence.scoreboard(c))["same_races"] is not None


def test_two_tests_run_side_by_side_and_never_share_a_bet(monkeypatch):
    monkeypatch.setattr(evidence, "ROUND_START", NOW - timedelta(hours=1))
    monkeypatch.setattr(evidence, "ROUND_SIZE", 2)
    rows = ((2.0, 2, 'TB'), (2.99, 2, 'TB'), (2.5, 2, 'TB'), (2.5, 2, 'GRY'), (2.5, 2, 'HRN'), (2.2, 1, 'TB'), (1.9, 2, 'GRY'), (3.0, 2, 'TB'))
    for n, (price, stake, sport) in enumerate(rows, 1):
        race(f"1.{n}", start=-30)
        store.run(lambda c: c.execute("UPDATE market SET sport = ? WHERE market_id = ?", (sport, f"1.{n}")))
        store.run(lambda c: c.execute(
            "INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, price_taken, "
            "chain_seq, lock_time_utc) VALUES (?,?,'MATCH','betfair_au','Bravo',?,?,?,?)",
            (f"T{n}", f"1.{n}", stake, price, n, stamp(-35))))
    record(Exchange())
    a, b = store.run(evidence.scoreboard)["round"]["tests"]
    assert (b["bets"], b["won"], a["bets"], a["won"]) == (2, 2, 2, 2)  # past the limit, off the price or at $1: left out
    assert b["net_dollars"] == round(2 * (1.0 + 1.99) * 0.95, 2)


def test_results_are_hourly_only_while_a_round_runs(monkeypatch):
    def asked_after(minutes, start):
        monkeypatch.setattr(evidence, "ROUND_START", start)
        with db_conn() as conn:
            conn.execute("DELETE FROM fetch_log")
            day = NOW.astimezone(evidence.PERTH).strftime("%Y-%m-%d")
            for n in range(3):
                conn.execute("INSERT INTO fetch_log (at_epoch, day_awst, kind) VALUES (?,?,'results')",
                             (NOW.timestamp() - minutes * 60 - n * 3600, day))
        client = Exchange()
        record(client)
        return len(client.calls)

    from contextlib import contextmanager

    @contextmanager
    def db_conn():
        conn = db.connect()
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    race("1.1")
    assert asked_after(61, NOW - timedelta(hours=evidence.ROUND_HOURS + 1)) == 0      # over: the usual three a day are used
    assert asked_after(30, NOW - timedelta(minutes=10)) == 0   # running, but asked half an hour ago
    assert asked_after(61, NOW - timedelta(minutes=10)) == 1


def test_the_coach_counts_the_list_and_its_ai_speaks_once_a_day(monkeypatch):
    from backend import coach, dispatch
    monkeypatch.setattr(coach, "SMALL", 2)
    for n in range(1, 4):
        race(f"1.{n}", start=-30)
        store.run(lambda c: c.execute(
            "INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, price_taken, "
            "chain_seq, lock_time_utc) VALUES (?,?,'MATCH','betfair_au',?,2,2.5,?,?)",
            (f"T{n}", f"1.{n}", "Bravo" if n == 1 else "Alpha", n, stamp(-35))))
    record(Exchange())
    line = store.run(coach.plan)["lines"][0]
    assert (line["bets"], line["won"], line["net_dollars"]) == (3, 1, round(2 * 1.5 * 0.95 - 4, 2))
    asked = []

    def ask(agent, role, chain, system, user, parse, **_):
        asked.append(user)
        return parse('{"ideas": ["Try fewer long shots.", "This wins 90% of the time."]}'), "groq", "id"

    monkeypatch.setattr(dispatch, "ask", ask)
    assert coach.ideas(NOW) == ["Try fewer long shots."]  # a figure it made up is dropped
    assert coach.ideas(NOW) == [] and len(asked) == 1
    assert store.run(coach.plan)["ideas"] == ["Try fewer long shots."]
    assert not any(n["ticket_id"].startswith("PLAN") for n in store.run(coach.notes))


def test_one_unfinished_race_does_not_hide_the_finished_ones():
    for n in range(1, 6):
        race(f"1.{n}", start=-60 - n)

    class Mixed(Exchange):
        """Betfair's rule: with one still open, only it and one just closed come back."""
        def call(self, method, payload):
            found = super().call(method, payload)
            if "1.1" in payload["marketIds"]:
                return [{"marketId": "1.1", "status": "OPEN", "runners": []}] + [b for b in found if b["marketId"] == "1.2"]
            return found

    client = Mixed()
    assert record(client) == 4 and len(client.calls) == 2
    assert store.run(lambda c: evidence.due(c, NOW)) == ["1.1"]


def test_a_match_is_given_time_to_finish():
    for market_id, sport, start in (("1.1", "NBA", -60), ("1.2", "NBA", -200), ("1.3", "CRICKET", -200), ("1.4", "CRICKET", -310)):
        race(market_id, start=start)
        store.run(lambda c: c.execute("UPDATE market SET sport = ? WHERE market_id = ?", (sport, market_id)))
    assert store.run(lambda c: evidence.due(c, NOW)) == ["1.4", "1.2"]


def test_a_hundred_waiting_races_are_asked_about_in_one_request():
    for n in range(1, 106):
        race(f"1.{n}")
    ids = store.run(lambda c: evidence.due(c, NOW))
    assert len(ids) == 100  # Betfair's most without prices: 200 points at 2 a market
    client = Exchange()
    assert record(client) == 100 and len(client.calls) == 1
