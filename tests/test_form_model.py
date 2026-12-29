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
