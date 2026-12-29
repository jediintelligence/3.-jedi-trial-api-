import db
from backend import history, store


def race(number, start, result=None, recorded=None):
    market = f"h.{number}"
    def write(c):
        c.execute("INSERT OR IGNORE INTO market (market_id, sport, market_type, event_start_utc, venue, market_name) "
                  "VALUES (?,'GRY','MATCH',?,'Cannington','R1 520m')", (market, start))
        for i, name in enumerate(("1. Fast Jet", "2. Slow Coach"), 1):
            c.execute("INSERT OR IGNORE INTO runner (market_id, selection_id, saddlecloth, name) VALUES (?,?,?,?)",
                      (market, i, i, name))
        if result:
            for name, status in zip(("1. Fast Jet", "2. Slow Coach"), result):
                c.execute("INSERT OR IGNORE INTO race_result (market_id, runner, status, recorded_at_utc) "
                          "VALUES (?,?,?,?)", (market, name, status, recorded))
    store.run(write)
    return market


def test_only_what_was_known_before_the_start_is_read():
    db.init_db()
    race(1, "2026-12-01T10:00:00Z", ("WINNER", "LOSER"), "2026-12-01T11:00:00Z")
    now = race(2, "2026-12-11T10:00:00Z", ("LOSER", "WINNER"), "2026-12-11T11:00:00Z")
    race(3, "2026-12-20T10:00:00Z", ("WINNER", "LOSER"), "2026-12-20T11:00:00Z")
    found = store.run(lambda c: history.features(c, now))["1. Fast Jet"]
    assert (found["starts"], found["wins"], found["here_starts"], found["days_since"]) == (1, 1, 1, 10)
    assert found["here_chance"] == 58  # one win in one, pulled toward an even field


def test_a_numbered_result_matches_the_plain_racecard_name():
    db.init_db()
    race(11, "2026-11-01T10:00:00Z", ("WINNER", "LOSER"), "2026-11-01T11:00:00Z")
    now = race(12, "2026-11-11T10:00:00Z")
    store.run(lambda c: c.execute("UPDATE runner SET name = substr(name, 4) WHERE market_id IN ('h.11','h.12')"))
    found = store.run(lambda c: history.features(c, now))["Fast Jet"]
    assert (found["starts"], found["wins"]) == (1, 1)
