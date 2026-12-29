"""Other sports, boards, futures, drift and timeouts."""
import time
from datetime import datetime, timedelta, timezone

import pytest

import agent_read
import auth
import db
import engine
import fetcher
import fusion
from app import app
from backend import boards, clv, markets, ondemand, pool, racing_authorities, signals, sports, store

NOW = datetime.now(timezone.utc).replace(microsecond=0)


def iso(hours):
    return (NOW + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture(autouse=True)
def own_database(monkeypatch, tmp_path):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "p.sqlite"))
    db.init_db()
    sports.reset()
    monkeypatch.setattr(markets, "PRICE_WINDOW_MINUTES", 10**6)  # price everything listed
    monkeypatch.setattr(markets, "PULL_NEAREST", 20)
    monkeypatch.setattr(markets, "PULL_LEAD_MINUTES", 10**6)
    monkeypatch.setattr(markets, "FUTURES_ONLY", ())  # most tests here use AFL and NRL matches


def sides(p):
    offer = [{"price": p, "size": 10}]
    return {"availableToBack": offer, "availableToLay": offer}


def market(market_id, event, competition, prices, code="MATCH_ODDS", hours=3, betting="ODDS"):
    listed = {"marketId": market_id, "marketName": "Match Odds", "marketStartTime": iso(hours),
              "competition": {"name": competition}, "event": {"name": event},
              "description": {"marketType": code, "bettingType": betting},
              "runners": [{"selectionId": i, "runnerName": n} for i, n in enumerate(prices, 1)]}
    book = {"marketId": market_id, "status": "OPEN", "inplay": False, "runners": [
        {"selectionId": i, "status": "ACTIVE", "ex": sides(p)}
        for i, p in enumerate(prices.values(), 1)]}
    return listed, book


TYPES = {"Australian Rules": "a", "Rugby League": "b", "Basketball": "c", "Tennis": "d", "Cricket": "e",
         "Boxing": "f", "Soccer - Association": "z"}
LISTED = {
    "a": [market("2.1", "Lions v Cats", "AFL", {"Lions": 1.5, "Cats": 2.8}),
          market("2.2", "Reserves", "AFL Reserves", {"A": 1.5, "B": 2.8}),
          market("2.3", "Lions v Cats", "AFL", {"Lions": 1.9, "Cats": 1.9}, code="HANDICAP"),
          market("2.4", "Line", "AFL", {"Over": 1.9, "Under": 1.9}, code="HANDICAP", betting="LINE")],
    "b": [market("3.1", "Broncos v Storm", "NRL Premiership", {"Broncos": 1.8, "Storm": 2.1}, hours=30)],
    "c": [market("4.1", "Kings v Heat", "Australian NBL", {"Kings": 1.8, "Heat": 2.1})],
    "d": [market("5.1", "Sinner v Alcaraz", "Australian Open 2027", {"Sinner": 1.7, "Alcaraz": 2.3})],
    "e": [market("6.1", "Scorchers v Sixers", "Big Bash League", {"Scorchers": 1.6, "Sixers": 2.5}, hours=100),
          market("6.2", "W", "Women's Big Bash League", {"X": 1.6, "Y": 2.5})],
    "f": [market("7.1", "Tszyu v Opponent", "UFC Fight Night", {"Tszyu": 1.4, "Opponent": 3.2}),
          market("7.2", "A v B", "Boxing Matches", {"A": 1.4, "B": 3.2})],
}
OUTRIGHT = market("2.9", "Premiership", "AFL", {"Lions": 4.0, "Cats": 6.0}, code="OUTRIGHT_WINNER", hours=2000)


class Client:
    def call(self, method, payload):
        if method == "listEventTypes":
            return [{"eventType": {"id": i, "name": n}} for n, i in TYPES.items()]
        if method == "listMarketCatalogue":
            wanted = payload["filter"]
            if "marketIds" in wanted:
                return [m for rows in LISTED.values() for m, _ in rows if m["marketId"] in wanted["marketIds"]]
            if "marketStartTime" not in wanted:
                return [OUTRIGHT[0]] if "a" in wanted["eventTypeIds"] else []
            return [m for i in wanted["eventTypeIds"] for m, _ in LISTED.get(i, [])]
        books = {m["marketId"]: b for rows in LISTED.values() for m, b in rows}
        books["2.9"] = OUTRIGHT[1]
        return [books[i] for i in payload["marketIds"]]


def load(tick=True):
    conn = db.connect()
    if tick:  # the owner switches names on after the feed has returned them
        for sport, name in (("AFL", "AFL"), ("NRL", "NRL Premiership"), ("TENNIS", "Australian Open 2027")):
            conn.execute("INSERT OR IGNORE INTO competition VALUES (?,?,1,?)", (sport, name, iso(0)))
        conn.commit()
    fetcher.fetch_sports(conn, Client(), NOW)
    fetcher.price(conn, Client(), NOW)
    conn.close()


def kinds():
    return dict(store.run(lambda c: c.execute("SELECT market_id, market_type FROM market").fetchall()))


def owner_headers():
    conn = db.connect()
    who = auth.join(conn, "p" * 20)
    with conn:
        conn.execute("UPDATE members SET owner = 1, can_settle = 1 WHERE member_id = ?", (who["member_id"],))
    conn.close()
    return {"Authorization": "Bearer " + who["token"]}


def test_only_mapped_types_and_allowed_competitions_are_stored():
    load()
    assert set(sports.event_types(Client()).values()) == {"AFL", "NRL", "NBA", "TENNIS", "CRICKET", "COMBAT"}
    assert kinds() == {"2.1": "MATCH", "2.3": "LINE", "2.9": "FUTURES", "3.1": "MATCH", "5.1": "MATCH",
                       "6.1": "MATCH", "7.1": "MATCH"}
    counts = {r["id"]: r["markets"] for r in store.run(lambda c: boards.counts(c, NOW))}
    assert counts["AFL"] == 2 and counts["NBA"] == 0 and counts["COMBAT"] == 1
    made = store.run(lambda c: c.execute("SELECT market_id FROM trial_ticket ORDER BY 1").fetchall())
    assert [r[0] for r in made] == ["2.1", "2.3", "3.1", "5.1", "6.1", "7.1"]  # real tickets, none for futures


def test_two_way_separation_band():
    """A two-way pick clears separation from 62.5% up, and never clears coverage without data."""
    assert fusion.separation_needed(2) == 1.25
    for share, clears in ((0.70, True), (0.55, False)):
        read = {1: share, 2: 1 - share}
        reads = agent_read.Reads({"AFL_STRUCTURE": read, "AFL_FORM": read}, {1: share, 2: 1 - share}, set(), set(),
                                 None, None, NOW, stub=False)
        prices = {1: 1 / share, 2: 1 / (1 - share)}
        failed = fusion.fuse("AFL", prices, reads, NOW)["failed"]
        assert ("separation" not in failed) is clears and "coverage" in failed


def test_boards_follow_the_horizons_and_say_market_only():
    load()
    day = store.run(lambda c: boards.build(c, "48h", NOW, 0.05))
    week = store.run(lambda c: boards.build(c, "week", NOW, 0.05))
    assert "6.1" not in {r["market_id"] for r in day["singles"]} and "6.1" in {r["market_id"] for r in week["singles"]}
    assert all(r["market_only"] and r["ev"] < 0 for r in week["singles"])
    assert [r["p"] for r in week["singles"]] == sorted((r["p"] for r in week["singles"]), reverse=True)
    assert week["multis"] == []  # two market-only legs are never combined
    assert week["best"] and len(week["best"]) <= 20
    for sport in markets.RAIL:
        assert sum(sport in r["sports"] for r in week["best"]) <= 3


def test_multis_with_a_model_leg_lead_and_market_only_pairs_fill():
    load()
    store.run(lambda c: c.execute(
        "INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, "
        "selection_source, confidence, gates_failed) VALUES ('m','7.1','MATCH','betfair_au','Tszyu',1,'FUSION',0.7,'')"))
    built = store.run(lambda c: boards.build(c, "today", NOW, 0.05))
    assert built["multis"]
    for multi in built["multis"]:
        assert len(multi["sports"]) == 2 and multi["price"] >= 2.0
    assert sum(leg["market_only"] for leg in built["multis"][0]["legs"]) == 1
    assert not built["best"][0]["market_only"]


def test_search_finds_runner_meeting_and_sport():
    load()
    for words, market_id in (("sinner", "5.1"), ("lions v", "2.1"), ("cricket", "6.1")):
        assert market_id in {r["market_id"] for r in store.run(lambda c: boards.search(c, words, NOW))}
    with pytest.raises(ValueError):
        store.run(lambda c: boards.search(c, "a", NOW))


def test_futures_book_locks_at_the_price_and_stays_off_the_boards():
    load()
    client, head = app.test_client(), owner_headers()
    body = {"market_id": "2.9", "runner": "Lions", "stake": 2.5}
    assert client.post("/futures/add", json={**body, "stake": 12}, headers=head).status_code == 400
    assert client.post("/futures/add", json=body, headers=head).get_json()["price_taken"] == 4.0
    store.run(lambda c: c.execute("INSERT INTO quote_history (market_id, runner, price, fetched_at_utc) VALUES ('2.9','Lions',3.2,?)", (iso(1),)))
    held = client.get("/futures", headers=head).get_json()["book"][0]
    assert held["stake"] == 2.5 and held["clv"] == 25.0
    assert client.get("/cards", headers=head).get_json()["cards"] == []
    week = client.get("/boards?horizon=week", headers=head).get_json()
    assert "2.9" not in {r["market_id"] for r in week["singles"]}
    assert all(o["url"] == "" for o in week["operators"])


def test_price_drift_pushes_a_little_and_a_slow_market_drops(monkeypatch):
    base = {"X": {1: 0.5, 2: 0.5}}
    pushed = fusion.pool(base, None, 0.0, drift={1: 0.1 * 0.4})
    assert 0.5 < pushed[1] < 0.52
    with pytest.raises(TimeoutError):
        signals._within(0.05, lambda gone: time.sleep(0.3))
    assert signals._within(1, lambda gone: 7) == 7


def test_authorities_are_listed_for_every_sport():
    rows = store.run(lambda c: c.execute("SELECT sport, market_type FROM settlement_authority").fetchall())
    for sport in ("AFL", "NRL", "NBA", "CRICKET", "TENNIS", "COMBAT"):
        assert (sport, "MATCH") in rows and (sport, "LINE") in rows
    assert sum(1 for r in rows if r[1] == "FUTURES") == 2


def test_only_the_five_seeded_start_switched_on():
    load(tick=False)
    assert set(kinds()) == {"2.1", "2.3", "2.9", "5.1", "6.1", "7.1"}  # AFL is on too; NRL Premiership is not "NRL"
    for sport, name, on in (("NBA", "NBA", True), ("TENNIS", "ATP Brisbane 2027", True), ("TENNIS", "WTA Adelaide", True),
                            ("TENNIS", "ATP Challenger Tour", False), ("CRICKET", "Women's Big Bash League", False),
                            ("COMBAT", "Boxing Matches", False), ("AFL", "AFL Reserves", False), ("NBA", "Australian NBL", False)):
        assert markets.seeded(sport, name) is on, name
    names = {(c["sport"], c["name"]) for c in store.run(sports.competitions)}
    assert ("AFL", "AFL Reserves") in names and ("NBA", "Australian NBL") in names
    client, head = app.test_client(), owner_headers()
    body = {"sport": "AFL", "name": "AFL", "allowed": True}
    assert client.post("/competitions", json={**body, "name": "Typed Guess"}, headers=head).status_code == 400
    assert client.post("/competitions", json=body, headers=head).status_code == 200
    load(tick=False)
    assert "2.1" in kinds() and "2.2" not in kinds()


def ticket(ticket_id):
    return store.run(lambda c: store.rows(c, "SELECT * FROM trial_ticket WHERE ticket_id = ?", (ticket_id,)))[0]


def test_a_non_racing_ticket_locks_and_settles():
    load()
    held = ticket("BF-2.1")
    assert held["selection"] == "Lions" and held["gates_failed"] == "" and held["gates_flags"].startswith("MARKET_ONLY")
    assert held["agents"] == "[]" and 0.625 < held["confidence"] < 0.75
    assert "separation" in ticket("BF-3.1")["gates_failed"]  # a near-even match does not pass
    conn = db.connect()
    soon = NOW + timedelta(hours=2, minutes=40)
    store.run(lambda c: c.execute("UPDATE market SET event_start_utc = ? WHERE market_id = '2.1'",
                                  ((datetime.now(timezone.utc) + timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ"),)))
    import locker
    assert locker.lock_due(conn) == ["BF-2.1"] and soon
    done = engine.settle_ticket(conn, result_id="R1", ticket_id="BF-2.1", outcome="WIN",
                                official_source_url="https://www.afl.com.au/match/1", entered_by="M-a")
    conn.close()
    assert done and ticket("BF-2.1")["price_taken"] == 1.5


class Tapped(Client):
    def __init__(self, fail=0, price=1.45):
        self.fail, self.price, self.calls = fail, price, 0

    def call(self, method, payload):
        if method == "listMarketCatalogue" and "marketIds" in payload["filter"]:
            self.calls += 1
            if self.calls <= self.fail:
                raise fetcher.FetchError("TRANSPORT", 0)
            return [LISTED["a"][0][0]]
        if method == "listMarketBook":
            book = dict(LISTED["a"][0][1])
            book["runners"] = [{"selectionId": i, "status": "ACTIVE", "ex": sides(p)}
                               for i, p in ((1, self.price), (2, round(1 / (1.03 - 1 / self.price), 2)))]
            return [book]
        return super().call(method, payload)


def test_a_tapped_lock_fetches_inside_the_spacing_and_counts():
    load()
    stamp = time.time()  # a set cycle has only just run
    store.run(lambda c: c.execute("UPDATE quote_governor SET last_poll_epoch = ?, last_reset_date_utc = ?, "
                                  "daily_cycles_used = 1", (stamp, engine.today_utc())))
    api = Tapped(fail=2)
    conn = db.connect()
    done = ondemand.lock(conn, "BF-2.1", api=api)
    conn.close()
    assert api.calls == 3 and done["price_taken"] == 1.45 and done["chain_seq"] == 1
    row = store.run(lambda c: c.execute("SELECT daily_cycles_used, last_poll_epoch FROM quote_governor").fetchone())
    assert row == (1, stamp)  # not a cycle, and the next set cycle is not pushed back


def test_three_failures_report_no_price_and_lock_nothing():
    load()
    api = Tapped(fail=9)
    conn = db.connect()
    with pytest.raises(ondemand.NoPrice, match="No price"):
        ondemand.lock(conn, "BF-2.1", api=api)
    with pytest.raises(ValueError, match="fails"):
        ondemand.lock(conn, "BF-2.1", api=Tapped(price=1.95))  # moved: no longer passes
    with pytest.raises(ValueError, match="did not pass"):
        ondemand.lock(conn, "BF-3.1", api=Tapped())
    conn.close()
    assert api.calls == 3 and ticket("BF-2.1")["chain_seq"] is None


def test_only_six_taps_a_day():
    load()
    import locker
    conn = db.connect()
    for n in range(6):
        locker.log_fetch(conn, "ondemand", datetime.now(timezone.utc) + timedelta(microseconds=n))
    with pytest.raises(ondemand.NoPrice, match="six"):
        ondemand.lock(conn, "BF-2.1", api=Tapped())
    conn.close()


def test_a_result_must_come_from_the_meetings_own_state():
    def add(c):
        c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc) VALUES ('v1','TB','MATCH',?)", (iso(1),))
        c.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake) "
                  "VALUES ('v','v1','MATCH','betfair_au','X',1)")
        racing_authorities.remember(c, "v1", "Australia/Melbourne")
    store.run(add)
    store.run(lambda c: racing_authorities.check(c, "v", "https://www.racing.com/results"))
    with pytest.raises(ValueError, match="racing.com"):
        store.run(lambda c: racing_authorities.check(c, "v", "https://racingwa.com.au/r"))
    pattern = store.run(lambda c: c.execute("SELECT url_pattern FROM settlement_authority WHERE sport='TB'").fetchone()[0])
    import re
    for domain in ("racingnsw.com.au", "racing.com", "racingqueensland.com.au", "tasracing.com.au", "trnt.org.au"):
        assert re.match(pattern, f"https://www.{domain}/x")
    assert not re.match(pattern, "https://example.com/x")


def test_the_top_three_locks_get_a_closing_sample():
    load()
    now = datetime.now(timezone.utc).replace(hour=2, minute=0, second=0, microsecond=0)
    start = (now + timedelta(seconds=100)).strftime("%Y-%m-%dT%H:%M:%SZ")
    def add(c):
        for n, share in enumerate((0.70, 0.68, 0.66, 0.64)):
            c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc) VALUES (?, 'AFL', 'MATCH', ?)",
                      (f"s{n}", start))
            c.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, "
                      "confidence, chain_seq) VALUES (?,?, 'MATCH', 'betfair_au', 'Lions', 1, ?, ?)",
                      (f"k{n}", f"s{n}", share, n + 1))
    store.run(add)
    conn = db.connect()
    assert clv.run(conn, api=Tapped(), now=now) == ["k0", "k1", "k2"]
    assert clv.run(conn, api=Tapped(), now=now) == []  # the fourth is not ranked, and three is the limit
    conn.close()


def test_a_market_only_ticket_names_the_gates_it_skipped():
    load()
    card = app.test_client().get("/cards/BF-6.1", headers=owner_headers()).get_json()["card"]
    assert card["gate_line"].startswith("3 of 9, AI layer absent. Run: Mode PASS, flagged, uncalibrated; Band PASS; Fresh PASS.")
    assert "Skipped: Quorum, Slope, PSI, Veto, Skeptic, Coverage." in card["gate_line"]


def test_no_state_no_settlement():
    def add(c):
        c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc, venue) VALUES ('n1','HRN','MATCH',?,'Darwin')", (iso(1),))
        c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc, venue) VALUES ('w1','TB','MATCH',?,'Ascot')", (iso(1),))
    store.run(add)
    with pytest.raises(ValueError, match="cannot be settled"):
        store.run(lambda c: racing_authorities.check_market(c, "n1", "https://trnt.org.au/x"))
    store.run(lambda c: racing_authorities.remember(c, "n1", "Australia/Darwin"))
    with pytest.raises(ValueError, match="cannot be settled"):  # a state, but no NT harness body
        store.run(lambda c: racing_authorities.check_market(c, "n1", "https://trnt.org.au/x"))
    store.run(lambda c: racing_authorities.backfill(c, fetcher.WA_VENUES))
    store.run(lambda c: racing_authorities.check_market(c, "w1", "https://www.racingwa.com.au/r"))


def test_no_body_no_lock():
    def add(c):
        c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc) VALUES ('nt','HRN','MATCH',?)", (iso(0.2),))
        c.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, "
                  "selection_source, gates_failed) VALUES ('nt','nt','MATCH','betfair_au','X',1,'FUSION','')")
        c.execute("INSERT INTO quote VALUES ('nt', 3.0, ?)", (iso(0),))
        racing_authorities.remember(c, "nt", "Australia/Darwin")
    store.run(add)
    import locker
    conn = db.connect()
    assert locker.lock_due(conn) == []
    with pytest.raises(ValueError, match="no result body"):
        ondemand.lock(conn, "nt", api=Tapped())
    conn.close()
    assert racing_authorities.out("HRN", "Australia/Darwin") and not racing_authorities.out("TB", "Australia/Darwin")


def test_the_summer_tennis_events_start_switched_on():
    for name in ("Australian Open 2027", "United Cup", "Brisbane International", "Sydney International",
                 "Adelaide International", "Melbourne Summer Set", "Melbourne Summer Series", "Wimbledon", "US Open"):
        assert markets.seeded("TENNIS", name), name
    assert not markets.seeded("TENNIS", "Australian Open Qualifying")


def test_boards_show_the_days_lock_ceiling():
    taps = app.test_client().get("/boards", headers=owner_headers()).get_json()["taps"]
    assert taps == {"used": 0, "limit": 6}


def test_tracks_come_from_the_feed_and_eastern_ones_wait_for_a_state(monkeypatch):
    monkeypatch.setattr(racing_authorities, "KNOWN", {})  # as for a track nobody has listed
    def add(c):
        for mid, venue in (("b1", "Ballarat"), ("p1", "Pinjarra")):
            c.execute("INSERT INTO market (market_id, sport, market_type, venue) VALUES (?,'TB','MATCH',?)", (mid, venue))
        racing_authorities.remember_all(c, [("b1", "Australia/Sydney", "Ballarat"), ("p1", "Australia/Perth", "Pinjarra")])
    store.run(add)
    assert store.run(racing_authorities.unmatched) == ["ballarat", "pinjarra"]  # every new track asks
    assert not store.run(lambda c: racing_authorities.lockable(c, "b1"))
    assert not store.run(lambda c: racing_authorities.lockable(c, "p1"))
    store.run(lambda c: racing_authorities.remember(c, "p1", "Australia/Perth", ""))  # no venue: time zone
    assert store.run(lambda c: racing_authorities.lockable(c, "p1"))
    client, head = app.test_client(), owner_headers()
    assert client.post("/tracks", json={"name": "typed", "state": "VIC"}, headers=head).status_code == 400
    assert client.post("/tracks", json={"name": "ballarat", "state": "VIC"}, headers=head).status_code == 200
    assert client.get("/tracks", headers=head).get_json()["unmatched"] == ["pinjarra"]
    assert store.run(lambda c: c.execute("SELECT state FROM market_state WHERE market_id='b1'").fetchone()) == ("VIC",)



def test_afl_and_nrl_load_futures_only(monkeypatch):
    monkeypatch.setattr(markets, "FUTURES_ONLY", ("AFL", "NRL"))
    assert markets.seeded("AFL", "AFL") and markets.seeded("NRL", "NRL") and not markets.seeded("AFL", "Brownlow Medal 2027")
    load()
    assert kinds()["2.9"] == "FUTURES" and not {"2.1", "2.3", "3.1"} & set(kinds())
    board = app.test_client().get("/futures", headers=owner_headers()).get_json()
    assert [m["market_id"] for m in board["markets"]] == ["2.9"]


def test_greyhounds_without_form_are_market_only():
    runners = [(1, "1. Fast", 2.3, 2.2), (2, "2. Slow", 5.0, 4.8), (3, "3. Other", 6.0, 5.8)]
    ticket = fetcher.price_ticket(runners)
    assert ticket["selection"] == "1. Fast" and ticket["flags"][0] == "MARKET_ONLY" and ticket["failed"] == []
    assert not fetcher.has_form("GRY", "none", {})


def test_the_pool_is_bounded_and_drops_a_slow_item_alone():
    live, peak = [], []
    def work(n, gone):
        live.append(n)
        peak.append(len(live))
        time.sleep(0.4 if n == 3 else 0.02)
        live.remove(n)
        return n
    out = pool.run(work, range(20), deadline=5, per_item=0.2)
    assert max(peak) <= 8 and out[3][0] is False and [v for ok, v in out if ok] == [n for n in range(20) if n != 3]
    late = pool.run(lambda n, gone: time.sleep(0.2), range(40), deadline=0.1)
    assert not any(ok for ok, _ in late)


def test_futures_exposure_is_capped():
    load()
    client, head = app.test_client(), owner_headers()
    def add(n, stake):
        store.run(lambda c: (c.execute("INSERT INTO market (market_id, sport, market_type, scheduled_conclusion_utc) "
                                       "VALUES (?, 'AFL', 'FUTURES', ?)", (f"f{n}", iso(2000))),
                             c.execute("INSERT INTO quote_history (market_id, runner, price, fetched_at_utc) VALUES (?, 'Lions', 4.0, ?)", (f"f{n}", iso(0)))))
        return client.post("/futures/add", json={"market_id": f"f{n}", "runner": "Lions", "stake": stake}, headers=head)
    assert [add(n, 3).status_code for n in range(4)] == [200, 200, 200, 400]  # 9% held, 12% would pass the cap
    assert add(9, 1.5).status_code == 400 and add(5, 2).status_code == 400
    assert client.get("/futures", headers=head).get_json()["exposure"] == 9


def test_a_lone_sport_still_fills_twenty():
    def add(c):
        for n in range(30):
            c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc, venue) VALUES (?,'GRY','MATCH',?,'x')",
                      (f"g{n}", iso(1)))
            for runner, price in (("a", 1.5), ("b", 3.0)):
                c.execute("INSERT INTO quote_history (market_id, runner, price, fetched_at_utc) VALUES (?,?,?,?)", (f"g{n}", runner, price, iso(0)))
    store.run(add)
    built = store.run(lambda c: boards.build(c, "today", NOW, 0.05))
    assert len(built["singles"]) == len(built["best"]) == boards.SIZE == 20


def test_the_ceiling_probe_stops_at_the_first_refusal():
    class Held:
        closed = 0
        def close(self):
            Held.closed += 1
    made = []
    def open_one():
        if len(made) == 5:
            raise RuntimeError("Postgres connect failed (OperationalError)")
        made.append(Held())
        return made[-1]
    assert db.ceiling(open_one=open_one) == (5, "Postgres connect failed (OperationalError)") and Held.closed == 5


def test_a_model_ticket_shows_all_nine_gates():
    from backend import market_only
    text = market_only.model_line("HRN", "", "", '[{"agent":"HRN_FORM","version":1,"provider":"rules"}]')
    assert text.startswith("9 of 9 run, model-backed by HRN_FORM v1 (rules). Mode PASS, flagged, uncalibrated; Quorum PASS")
    assert "Slope PASS, flagged, unmeasured; PSI PASS, flagged, unmeasured" in text and "Slope PASS;" not in text
    assert text.endswith("Mode, Slope, PSI, Veto.")


def _pick(sport, only, score, n):
    return {"sports": [sport], "legs": [{"sport": sport, "market_only": only, "market_id": str(n)}],
            "market_only": only, "score": score, "n": n}


def test_a_model_row_ranks_first_and_market_only_rows_fill_the_rest():
    model = [_pick("TB", False, -9, 0)]  # the worst price still ranks first
    spare = [_pick(s, True, -i / 10, i) for i, s in enumerate(("GRY", "GRY", "TB", "HRN", "CRICKET", "NBA"), 1)]
    found = [r["n"] for r in boards._best(spare + model)]
    assert found[0] == 0 and sorted(found) == list(range(7))


def test_board_three_keeps_a_model_pick_for_every_sport_that_has_one():
    crowd = [{"sports": ["TB", sport], "market_only": False, "score": 1, "n": n,
              "legs": [{"sport": "TB", "market_only": False, "market_id": str(n)},
                       {"sport": sport, "market_only": False, "market_id": str(n) + "b"}]}
             for n, sport in enumerate(("GRY", "GRY", "GRY"))]
    lone = _pick("HRN", False, -5, 9)
    out = boards._best(crowd + [_pick("TB", False, 0, 7), _pick("GRY", False, -1, 8), lone])
    assert {7, 8, 9} <= {r["n"] for r in out}


def test_board_three_sees_a_model_pick_that_board_one_left_off():
    def add(c):
        for n in range(4):
            c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc, venue) VALUES (?,'TB','MATCH',?,'x')",
                      (f"t{n}", iso(1)))
            for runner, price in (("a", 1.2), ("b", 6.0)):
                c.execute("INSERT INTO quote_history (market_id, runner, price, fetched_at_utc) VALUES (?,?,?,?)", (f"t{n}", runner, price, iso(0)))
        c.execute("INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, "
                  "selection_source, confidence, gates_failed) VALUES ('mm','t3','MATCH','betfair_au','b',1,'FUSION',0.3,'')")
    store.run(add)
    built = store.run(lambda c: boards.build(c, "today", NOW, 0.05))
    assert built["best"][0]["legs"][0]["market_id"] == "t3" and not built["best"][0]["market_only"]


def test_a_tapped_track_rewrites_the_state_on_every_stored_race():
    def add(c):
        for market_id, venue in (("a", "Ballarat"), ("b", "ballarat "), ("c", "BALLARAT")):
            c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc, venue) "
                      "VALUES (?,'GRY','MATCH',?,?)", (market_id, iso(-1), venue))
        c.execute("INSERT INTO market_state (market_id, state) VALUES ('a','NSW')")
        racing_authorities.remember(c, "c", "Australia/Sydney", "Ballarat")
        racing_authorities.map_track(c, "ballarat", "VIC")
        return c.execute("SELECT market_id, state FROM market_state WHERE market_id IN ('a','b','c') "
                         "ORDER BY market_id").fetchall()
    assert [tuple(r) for r in store.run(add)] == [("a", "VIC"), ("b", "VIC"), ("c", "VIC")]


def test_a_line_market_keeps_only_the_pair_nearest_even_money():
    ladder = {"A -21": 1.01, "B +21": 1.08, "A -4.5": 1.85, "B +4.5": 1.96, "A -10": 6.4, "B +10": 1.45, "B -4.5": 3.6, "A +4.5": 1.25}
    assert markets.even_line(ladder) == {"A -4.5": 1.85, "B +4.5": 1.96}
    assert markets.even_line({"A -6.5": 1.01, "B -6.5": 1.01}) == {}
    assert markets.even_line({"A": 1.9, "B": 1.92}) == {"A": 1.9, "B": 1.92}


def test_no_event_sits_on_two_horizons():
    load()
    found = [{leg["market_id"] for row in built["singles"] + built["best"] for leg in row.get("legs", [row])}
             for built in (store.run(lambda c: boards.build(c, h, NOW, 0.05)) for h in boards.HORIZONS)]
    assert not (found[0] & found[1] or found[0] & found[2] or found[1] & found[2])


def test_board_two_never_pairs_one_race_and_prefers_two_sports(monkeypatch):
    def leg(market_id, sport, event, p):
        return {"market_id": market_id, "sport": sport, "sports": [sport], "event": event,
                "start_utc": iso(1), "runner": market_id, "p": p, "price": 1.8, "ev": -0.1, "market_only": False,
                "stale": False, "soon": False, "actionable": False}
    open_picks = [leg("a", "TB", "Ascot R1", 0.6), leg("b", "TB", "Ascot R1", 0.6),
                  leg("c", "TB", "Ascot R2", 0.55), leg("d", "HRN", "Gloucester R1", 0.3)]
    monkeypatch.setattr(boards, "entries", lambda *a: [dict(x) for x in open_picks])
    monkeypatch.setattr(boards, "unpriced", lambda *a: [])
    multis = boards.build(None, "today", NOW, 0.05)["multis"]
    pairs = [tuple(l["market_id"] for l in m["legs"]) for m in multis]
    assert ("a", "b") not in pairs and ("a", "c") in pairs
    assert [len(set(m["sports"])) for m in multis] == sorted((len(set(m["sports"])) for m in multis), reverse=True)


def test_board_two_ranks_value_over_two_short_favourites(monkeypatch):
    def leg(market_id, sport, p, price):
        return {"market_id": market_id, "sport": sport, "sports": [sport], "event": market_id,
                "start_utc": iso(1), "runner": market_id, "p": p, "price": price, "ev": p * price - 1,
                "market_only": False, "stale": False, "soon": False, "actionable": False}
    open_picks = [leg("fav1", "TB", 0.70, 1.40), leg("fav2", "HRN", 0.70, 1.45),
                  leg("val1", "GRY", 0.40, 3.00), leg("val2", "AFL", 0.50, 2.40)]
    monkeypatch.setattr(boards, "entries", lambda *a: [dict(x) for x in open_picks])
    monkeypatch.setattr(boards, "unpriced", lambda *a: [])
    multis = boards.build(None, "today", NOW, 0.0)["multis"]
    first = {l["market_id"] for l in multis[0]["legs"]}
    assert first == {"val1", "val2"}                      # not the two favourites
    assert [m["ev"] * m["p"] for m in multis] == sorted((m["ev"] * m["p"] for m in multis), reverse=True)


def test_no_leg_sits_in_more_than_three_multis():
    rows = [{"legs": [{"market_id": "a"}, {"market_id": str(n)}]} for n in range(9)]
    assert len(boards._rotated(rows)) == boards.LEG_REPEAT == 3


def test_a_market_outside_the_book_range_gets_no_pick():
    assert markets.book_ok([2.0, 1.9]) and not markets.book_ok([1.4, 1.4]) and not markets.book_ok([4.0, 4.0])


def test_a_price_needs_size_and_matched_is_never_judged():
    runner = {"totalMatched": 0.0, "ex": sides(3.0)}
    assert markets.quote(runner) == (3.0, 3.0, 0.0)
    assert markets.quote({"ex": {**sides(3.0), "availableToLay": [{"price": 3.0}]}}) is None


def test_no_price_is_asked_for_when_nothing_is_close(monkeypatch):
    monkeypatch.setattr(markets, "PRICE_WINDOW_MINUTES", 30)
    conn = db.connect()
    fetcher.fetch_sports(conn, Client(), NOW)
    assert fetcher.price(conn, None, NOW) == "nothing inside the window"
    assert conn.execute("SELECT COUNT(*) FROM trial_ticket").fetchone() == (0,)
    conn.close()


def test_unpriced_markets_are_listed_and_only_board_markets_are_priced_to_the_budget(monkeypatch):
    monkeypatch.setattr(markets, "PRICE_WINDOW_MINUTES", 30)
    conn = db.connect()
    fetcher.fetch_sports(conn, Client(), NOW)
    early = boards.build(conn, "today", NOW, 0.05)
    assert early["singles"] and all(r["price"] is None and r["stale"] and not r["actionable"] for r in early["singles"])
    monkeypatch.setattr(markets, "PULL_LEAD_MINUTES", 15)
    assert fetcher.price(conn, Client(), NOW + timedelta(hours=2, minutes=40)) == "waiting for the nearest jump"
    near = NOW + timedelta(hours=2, minutes=50)  # 10 minutes before the first matches
    assert "racing tickets" in fetcher.price(conn, Client(), near)
    assert conn.execute("SELECT daily_cycles_used, credits_remaining FROM quote_governor").fetchone() == (0, 499)
    assert conn.execute("SELECT COUNT(*) FROM fetch_log WHERE kind = 'price'").fetchone() == (1,)
    assert fetcher.price(conn, Client(), near + timedelta(minutes=3)) == "too soon after the last price pull"
    fresh = [r for r in boards.build(conn, "today", near, 0.05)["singles"] if r["price"]]
    assert fresh and all(r["actionable"] for r in fresh)
    later = boards.build(conn, "today", near + timedelta(minutes=31), 0.05)["singles"]
    assert all(r["stale"] and not r["actionable"] for r in later)
    monkeypatch.setattr(markets, "PRICE_PULL_GAP_MINUTES", 0)
    monkeypatch.setattr(markets, "PRICE_PULLS_A_DAY", 1)
    assert fetcher.price(conn, Client(), near + timedelta(minutes=5)) == "today's price pulls are used"
    conn.close()


def test_spent_cycles_do_not_block_a_pull_and_the_counter_names_each_skip(monkeypatch):
    load()
    store.run(lambda c: c.execute("UPDATE quote_governor SET daily_budget = 2, daily_cycles_used = 2, "
                                  "last_reset_date_utc = ?", (engine.today_utc(),)))
    conn = db.connect()
    now = datetime.now(timezone.utc)
    for i in (1, 2):
        fetcher._tally(conn, now, "cycle_ok", -i)
    done = ondemand.lock(conn, "BF-2.1", api=Tapped(), now=now)
    assert done["chain_seq"] == 1
    line = ondemand.counter(conn, now)
    assert "pulls 2 of 300 (2 succeeded, 0 failed), cycles 2 of 2, CLV 0 of 3" in line
    fetcher._skip(conn, now + timedelta(seconds=1), "nothing inside the window")
    assert "checks skipped 1 (nothing inside the window 1)" in ondemand.counter(conn, now)
    conn.close()


def test_cycles_reset_at_perth_midnight_and_a_pull_adds_another_sport():
    load()
    conn = db.connect()
    perth_late = datetime(2026, 12, 28, 15, 59, tzinfo=timezone.utc)   # 23:59 Perth
    fetcher._tally(conn, perth_late, "cycle_ok")
    fetcher._perth_cycles(conn, perth_late)
    assert conn.execute("SELECT daily_cycles_used FROM quote_governor").fetchone() == (1,)
    midnight = perth_late + timedelta(minutes=1)
    fetcher._perth_cycles(conn, midnight)
    assert conn.execute("SELECT daily_cycles_used FROM quote_governor").fetchone() == (0,)
    assert "cycles 0 of 2" in ondemand.counter(conn, midnight)
    now = datetime.now(timezone.utc)
    rows = conn.execute("SELECT market_id, sport FROM market WHERE market_type <> 'FUTURES' "
                        "AND event_start_utc > ?", (now.strftime(fetcher.UTC_FORMAT),)).fetchall()
    first = rows[0][1]
    other = fetcher._other_sport(conn, now, first, {})
    assert len(other) <= 3 and len({s for s, _ in other.values()}) <= 1
    assert all(s != first for s, _ in other.values())
    conn.close()


def test_the_sweep_prices_what_has_no_fresh_price(monkeypatch):
    import fetcher
    asked = []
    monkeypatch.setattr(fetcher, "_price_racing", lambda conn, client, now, ids, checks: asked.extend(ids))
    monkeypatch.setattr(fetcher.sports, "due", lambda client, wanted: (asked.extend(wanted), ([], []))[1])
    monkeypatch.setattr(fetcher.sports, "store", lambda *a: None)
    db.init_db()

    def add(c):
        for market, sport, hours in (("s1", "GRY", 1), ("s2", "CRICKET", 30), ("s3", "TB", 200)):
            c.execute("INSERT INTO market (market_id, sport, market_type, event_start_utc) VALUES (?,?,'MATCH',?)",
                      (market, sport, iso(hours)))
    store.run(add)
    conn = db.connect()
    try:
        fetcher.sweep(conn, None, NOW)
    finally:
        conn.close()
    assert "s1" in asked and "s2" in asked and "s3" not in asked


def test_a_well_known_track_needs_no_asking():
    from backend import racing_authorities
    db.init_db()
    store.run(lambda c: c.execute("INSERT OR IGNORE INTO track (name, zone, state, seen_at_utc) "
                                  "VALUES ('pinjarra','Australia/Perth',NULL,'2026-12-29T00:00:00Z')"))
    store.run(racing_authorities.place_known)
    assert "pinjarra" not in store.run(racing_authorities.unmatched)


def test_wnbl_league_survives_repricing_and_does_not_relabel_nba():
    game, book = market('basket1', 'Perth v Sydney', 'Australian WNBL 2026/27', {'Perth': 1.7, 'Sydney': 2.3})
    game.update(sport='NBA', futures=False)
    nba = {**game, 'marketId': 'basket2', 'competition': {'name': 'NBA'}}
    def check(conn):
        sports.store(conn, [game, nba], [], NOW)
        assert {r['market_id']: r['sport'] for r in boards.unpriced(conn, 'today', NOW, set())} == {
            'basket1': 'WNBL', 'basket2': 'NBA'}
        sports.store(conn, [{**game, 'competition': None}], [book], NOW)
        assert boards.entries(conn, 'today', NOW, .05)[0]['sport'] == 'WNBL'
        assert boards.search(conn, 'WNBL', NOW)[0]['market_id'] == 'basket1'
        assert {r['id']: r['markets'] for r in boards.counts(conn, NOW) if r['markets']} == {'NBA': 1, 'WNBL': 1}
    store.run(check)
