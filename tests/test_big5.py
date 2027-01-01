import json
from datetime import datetime, timedelta, timezone

import pytest

import db
from backend import big5, boards, dispatch, racing_authorities, store, top20

NOW = datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc)
at = lambda m: (NOW + timedelta(minutes=m)).strftime(boards.FORMAT)


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "big.sqlite"))
    db.init_db()
    monkeypatch.setattr(top20, "_backing", lambda conn, ids: {})
    big5._said.clear()


def rows(n=14, age=5, tight=True):
    out = []
    for i in range(n):
        p = .32 + i * .03
        out.append({"market_id": f"M{i}", "sport": "GRY", "event": f"Track R{i}", "runner": f"{i}. Dog", "start_utc": at(30 + i * 60),
                    "priced_utc": at(-age), "p": p, "price": round(.97 / p, 2), "basis": "Price only", "stale": age > 30, "tight": tight,
                    "field": {f"{i}. Dog": (p, round(.97 / p, 2)), "9. Outsider": (.08, 12.0)}})
    return out


def use(monkeypatch, found):
    monkeypatch.setattr(boards, "entries", lambda conn, horizon, *a: [r for i, r in enumerate(found) if (i % 2 == 0) == (horizon == "today")])


def test_five_ranked_multis_for_each_payout_over_both_days(monkeypatch):
    use(monkeypatch, rows())
    big5.search(NOW)
    shown = store.run(lambda c: big5.show(c, NOW, .05))
    for least, listed in shown["lists"].items():
        assert len(listed) == 5
        backs = [round(m["back"] / big5.NEAR) for m in listed]
        assert backs == sorted(backs, reverse=True)
        for m in listed:
            assert m["price"] >= int(least.split(":")[-1]) and 2 <= len(m["legs"]) <= 5
            assert len({leg["event"] for leg in m["legs"]}) == len(m["legs"])
            assert all(leg["price"] <= 4 for leg in m["legs"])
    assert shown["runs"] == 1 and shown["count"] > 1000


def test_no_event_props_up_the_whole_five(monkeypatch):
    use(monkeypatch, rows())
    lists, _ = big5.find(store.run(lambda c: big5._legs(c, NOW, .05, big5.AGES[0])), .05)
    used = [leg["event"] for m in lists["10"][:5] for leg in m["legs"]]
    assert max(map(used.count, used)) <= 2


def test_loose_markets_are_left_out_and_old_prices_only_fill_a_short_list(monkeypatch):
    use(monkeypatch, rows(tight=False))
    assert store.run(lambda c: big5._legs(c, NOW, .05, big5.AGES[1])) == []
    use(monkeypatch, rows(age=300))
    assert store.run(lambda c: big5._legs(c, NOW, .05, big5.AGES[0])) == []
    big5.search(NOW)
    assert len(store.run(lambda c: big5.show(c, NOW, .05))["lists"]["10"]) == 5


def test_a_started_multi_drops_off_and_the_next_moves_up(monkeypatch):
    use(monkeypatch, rows())
    big5.search(NOW)
    later = NOW + timedelta(minutes=35)
    listed = store.run(lambda c: big5.show(c, later, .05))["lists"]["10"]
    assert listed and all(m["start_utc"] > later.strftime(boards.FORMAT) for m in listed)


def test_a_backed_multi_goes_ahead_of_a_level_one(monkeypatch):
    found = [{**r, "p": .3, "price": 3.3, "field": {r["runner"]: (.3, 3.3)}} for r in rows(8)]
    use(monkeypatch, found)
    monkeypatch.setattr(top20, "_backing", lambda conn, ids: {m: (set(), {"Dog"}) for m in ("M5", "M6")})
    lists, _ = big5.find(store.run(lambda c: big5._legs(c, NOW, .05, big5.AGES[0])), .05)
    assert {leg["market_id"] for leg in lists["10"][0]["legs"]} == {"M5", "M6"} and lists["10"][0]["backed"] == 2


def test_the_days_five_are_kept_once_and_scored(monkeypatch):
    use(monkeypatch, rows())
    big5.search(NOW)
    note = lambda: json.loads(store.run(lambda c: c.execute("SELECT note FROM coach_note WHERE ticket_id = 'TOP-2027-01-01'").fetchone()[0]))
    first = note()["big"]
    use(monkeypatch, rows(9))
    big5.search(NOW + timedelta(minutes=10))
    assert note()["big"] == first and len(first["10"]) == 5
    legs = first["10"][0][2]
    store.run(lambda c: c.executemany("INSERT INTO race_result (market_id, runner, status, recorded_at_utc) VALUES (?,?,'WINNER',?)",
                                      [(m, r, at(900)) for m, r in legs]))
    score = [s for s in store.run(lambda c: big5.show(c, NOW, .05))["score"] if s["name"] == "10"]
    assert score[0]["won"] == 1 and score[0]["net_dollars"] > 15


def test_the_watch_says_when_results_stop():
    def add(c):
        for i in range(10):
            c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc) VALUES (?,'GRY','MATCH',?)", (f"R{i}", at(-300)))
            c.execute("INSERT INTO quote_history (market_id, runner, price, fetched_at_utc) VALUES (?,'A',2.0,?)", (f"R{i}", at(-5)))
    store.run(add)
    found = {c["name"]: c["ok"] for c in store.run(lambda c: big5.checks(c, NOW))}
    assert not found["Race results"] and found["Prices coming in"]
    store.run(lambda c: c.executemany("INSERT INTO race_result (market_id, runner, status, recorded_at_utc) VALUES (?,'A','WINNER',?)",
                                      [(f"R{i}", at(-10)) for i in range(8)]))
    assert {c["name"]: c["ok"] for c in store.run(lambda c: big5.checks(c, NOW))}["Race results"]


def test_a_provider_that_only_fails_is_tried_every_few_hours(monkeypatch):
    dispatch.reset()
    monkeypatch.setenv("PROVIDER_OPENROUTER_KEY", "x")
    def add(c, status, ago, n=6):
        for i in range(n):
            c.execute("INSERT INTO agent_call (call_id, at_epoch, day_awst, day_provider, agent, role, provider, model, status) "
                      "VALUES (?,?,'d','d','A','sport','openrouter','m',?)", (f"{status}{ago}{i}", NOW.timestamp() - ago - i, status))
    store.run(lambda c: c.execute("INSERT INTO provider_limit (provider, model, rpm, rpd, measured_at_utc) VALUES ('openrouter','m:free',20,50,?)", (at(-60),)))
    store.run(lambda c: add(c, "429", 600))
    assert store.run(lambda c: dispatch.state(c, "openrouter", NOW))[1] == "resting after failures"
    assert store.run(lambda c: dispatch.state(c, "openrouter", NOW + timedelta(hours=3)))[0]
    store.run(lambda c: add(c, "OK", 300, 1))
    assert store.run(lambda c: dispatch.state(c, "openrouter", NOW))[0]


def test_the_tracks_the_feed_named_have_a_state():
    for name, state in (("leeton", "NSW"), ("q1 lakeside", "QLD"), ("longford", "TAS"), ("wagin", "WA"), ("burrumbeet", "VIC"),
                        ("busselton", "WA"), ("gilgandra", "NSW"), ("gundagai", "NSW")):
        assert racing_authorities.KNOWN[name] == state


def test_the_races_have_their_own_five_even_before_they_settle(monkeypatch):
    sports = [{**r, "sport": "TENNIS", "market_id": "S" + r["market_id"], "event": "S" + r["event"]} for r in rows()]
    use(monkeypatch, sports + rows(tight=False))
    big5.search(NOW)
    lists = store.run(lambda c: big5.show(c, NOW, .05))["lists"]
    said = lambda name: {leg["sport"] for m in lists[name] for leg in m["legs"]}
    assert said("10") == {"TENNIS"} and said("racing:10") == {"GRY"} and len(lists["racing:10"]) == 5


def test_a_new_track_is_matched_without_opening_the_app():
    from backend import runner
    store.run(lambda c: racing_authorities.remember(c, "M1", "Australia/Perth", "Busselton"))
    runner.work()
    assert store.run(lambda c: c.execute("SELECT state FROM track WHERE name = 'busselton'").fetchone()[0]) == "WA"
