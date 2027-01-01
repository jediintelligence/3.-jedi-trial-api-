import io

from backend import form_model

HEAD = "LOCAL_MEETING_DATE,TRACK,DISTANCE,SELECTION_ID,TAB_NUMBER,WIN_RESULT,PLACE_RESULT,WIN_BSP\n"


def make(tmp_path):
    db = form_model.new_store(tmp_path / "h.sqlite")
    lines = [f"{d}/11/2026,Angle Park,342,{s},{s},{'WINNER' if s == 2 else 'LOSER'},"
             f"{'WINNER' if s < 4 else 'LOSER'},{2 if s == 2 else 12}" for d in range(10, 20) for s in range(1, 5)]
    lines.append("2026-11-01,Angle Park,342,9,1,LOSER,LOSER,inf")
    form_model._add(db, form_model.rows_from("Greyhounds", io.StringIO(HEAD + "\n".join(lines))))
    form_model.index(db)
    return db


def test_picks_the_one_with_the_record(tmp_path):
    db = make(tmp_path)
    assert db.execute("SELECT COUNT(*) FROM run").fetchone()[0] == 40
    day = form_model._day("2026-12-29")
    best, chance = form_model.pick(db, "GRY", [(i, i) for i in range(1, 5)], "Angle Park", 342, day)
    assert best == 1 and 0.25 < chance < 1


def test_says_nothing_when_it_knows_too_little(tmp_path):
    db = make(tmp_path)
    assert form_model.pick(db, "GRY", [(i, 1) for i in (1, 50, 51, 52)], "Angle Park", 342, 800000) is None
    assert form_model.pick(db, "HRN", [(i, i) for i in range(1, 5)], "Angle Park", 342, 800000) is None


def test_saves_one_pick_for_an_upcoming_race(tmp_path):
    import sqlite3
    from datetime import datetime, timezone
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE market (market_id, sport, venue, market_name, event_start_utc);"
        "CREATE TABLE runner (market_id, selection_id, name, saddlecloth);"
        "CREATE TABLE race_result (market_id, runner, status);"
        "CREATE TABLE scratching (market_id, runner);"
        "CREATE TABLE history_pick (market_id TEXT PRIMARY KEY, runner, chance, made_at_utc);"
        "INSERT INTO market VALUES ('1.1','GRY','Angle Park','R1 342m Heat','2026-12-29T05:00:00Z');")
    conn.executemany("INSERT INTO runner VALUES ('1.1',?,?,NULL)", [(i, f"{i}. Dog {i}") for i in range(1, 5)])
    store, now = make(tmp_path), datetime(2026, 12, 29, 2, tzinfo=timezone.utc)
    assert form_model.make_picks(conn, store, now) == 1
    assert form_model.make_picks(conn, store, now) == 0
    assert form_model.saved(conn, "1.1")["runner"] == "2. Dog 2"
    conn.execute("INSERT INTO scratching VALUES ('1.1','2. Dog 2')")
    assert form_model.saved(conn, "1.1")["scratched"]
    conn.execute("DELETE FROM history_pick")
    assert form_model.make_picks(conn, store, now) == 0 or form_model.saved(conn, "1.1")["runner"] != "2. Dog 2"


def test_later_results_never_change_the_figures(tmp_path):
    db = make(tmp_path)
    day, field = form_model._day("2026-11-15"), [(i, i) for i in range(1, 5)]
    before = form_model.features(db, "GRY", field, "Angle Park", 342, day)[0]
    db.execute("UPDATE run SET won = 1 - won WHERE day >= ?", (day,))
    assert form_model.features(db, "GRY", field, "Angle Park", 342, day)[0] == before


def test_harness_abstains_on_sparse_history_and_ties():
    field = [('A', 2, 1), ('B', 0, 0), ('C', 0, 0)]
    assert form_model.harness_pick(field + [('D', 0, 0)]) is None
    assert form_model.harness_pick(field + [('D', 2, 1)]) is None
    assert form_model.harness_pick(field + [('D', 2, 0)])[0] == 'A'


def test_harness_only_uses_earlier_recorded_results(tmp_path, monkeypatch):
    import db
    from datetime import datetime, timezone
    from tests.test_locker import add
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / 'history.sqlite'))
    db.init_db()
    c = db.connect()
    add(c, 'H', 10)
    add(c, 'OLD', -120)
    c.execute("UPDATE market SET sport='HRN'")
    for i in range(4):
        c.execute("INSERT INTO runner(market_id, selection_id, name) VALUES ('MH',?,?)", (i, str(i)))
        c.execute("INSERT INTO runner_id VALUES ('MOLD',?,?)", (i, str(i)))
        c.execute("INSERT INTO race_result VALUES ('MOLD',?,?,?)",
                  (str(i), 'WINNER' if i == 0 else 'LOSER', '2099-01-01T00:00:00Z'))
    now = datetime.now(timezone.utc)
    assert form_model.harness(c, now) == 0
    c.execute("UPDATE race_result SET recorded_at_utc='2020-01-01T00:00:00Z'")
    assert form_model.harness(c, now) == 1
    assert form_model.harness(c, now) == 0
    assert form_model.saved(c, 'MH')['runner'] == '0'
    c.close()


def test_dog_value_wants_a_fair_price(tmp_path):
    db = make(tmp_path)
    day = form_model._day("2026-12-29")
    def field(back):
        return [(1, "1. A", 6.0, 5.8), (2, "2. B", 2.1, back), (3, "3. C", 6.0, 5.8), (4, "4. D", 6.0, 5.8)]
    name, chance, fair = form_model.dog_value(db, field(2.1), "Angle Park", 342, day)
    assert name == "2. B" and 0.4 < chance < 0.7
    assert form_model.dog_value(db, field(1.5), "Angle Park", 342, day)[2] < form_model.FAIR < fair
    assert form_model.dog_value(db, [(i + 50, n, f, b) for i, n, f, b in field(2.1)], "Angle Park", 342, day) is None
    assert form_model.dog_value(db, field(None), "Angle Park", 342, day) is None


def test_files_run_up_to_last_month():
    from datetime import date
    assert form_model.files(date(2027, 1, 1))[-1] == "2026_12.csv"
    assert form_model.files(date(2026, 12, 29))[-1] == "2026_11.csv"


def test_a_greyhound_is_not_picked_without_history_or_at_a_poor_price(monkeypatch):
    import fetcher
    runners = [(1, "1. A", 6.0, 5.8), (2, "2. B", 1.9, 1.88), (3, "3. C", 6.0, 5.8), (4, "4. D", 8.0, 7.8)]
    monkeypatch.setattr(form_model, "dog", lambda *a: None)
    assert fetcher.dog_ticket(runners, "x", "R1 342m", None)["failed"] == ["value"]
    monkeypatch.setattr(form_model, "dog", lambda *a: ("2. B", 0.55, 0.01))
    good = fetcher.dog_ticket(runners, "x", "R1 342m", None)
    assert good["selection"] == "2. B" and good["failed"] == [] and good["flags"] == ["MARKET_ONLY", "FORM"]
    monkeypatch.setattr(form_model, "dog", lambda *a: ("2. B", 0.5, -0.05))
    assert fetcher.dog_ticket(runners, "x", "R1 342m", None)["failed"] == ["value"]


def test_a_long_shot_needs_a_fair_price():
    import fetcher
    field = lambda back: [(1, "A", 3.3, back)] + [(i, f"R{i}", 9.0, 8.5) for i in range(2, 9)]
    assert "value" in fetcher.price_ticket(field(3.0))["failed"]
    assert "value" not in fetcher.price_ticket(field(4.5))["failed"]
