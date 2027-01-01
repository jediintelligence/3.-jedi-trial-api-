import json
from datetime import datetime, timedelta, timezone

from backend import boards, dispatch, store, top20

NOW = datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc)


def rows(n=30, age=5, sport="TB"):
    at = lambda m: (NOW + timedelta(minutes=m)).strftime(boards.FORMAT)
    out = []
    for i in range(n):
        p = .9 - i * .02
        out.append({"market_id": f"{sport}{i}", "sport": sport, "event": f"{sport} R{i}", "runner": f"{i + 1}. Runner {i}", "start_utc": at(20 + i),
                    "priced_utc": at(-age), "p": p, "price": round(.95 / p, 2), "basis": "Price only", "stale": age > 30, "tight": True,
                    "field": {f"{i + 1}. Runner {i}": (p, round(.95 / p, 2)), "9. Outsider": (.08, 12.0)}})
    return out


def build(monkeypatch, found, backing=None, sport="all"):
    monkeypatch.setattr(boards, "entries", lambda conn, horizon, *a: found if horizon == "today" else [])
    monkeypatch.setattr(top20, "_backing", lambda conn, ids: backing or {})
    monkeypatch.setattr(top20, "proof", lambda conn: [])
    monkeypatch.setattr(top20, "score", lambda conn: [])
    return top20.top(None, NOW, .05, sport)


def test_twenty_of_each_strictly_by_chance(monkeypatch):
    built = build(monkeypatch, [{**r, "p": r["p"] * .7, "price": round(.95 / r["p"] / .7, 2)} for r in rows()])
    for listed in (built["singles"], *built["multis"].values()):
        chances = [r["p"] for r in listed]
        assert len(listed) == 20 and chances == sorted(chances, reverse=True)
    for least, listed in built["multis"].items():
        for m in listed:
            p = 1
            for leg in m["legs"]:
                p *= leg["p"]
            assert abs(p - m["p"]) < 1e-9 and m["price"] >= int(least) and 2 <= len(m["legs"]) <= 4
            assert len({leg["event"] for leg in m["legs"]}) == len(m["legs"])
    assert "field" not in json.dumps(built)


def test_an_old_price_is_left_out_and_an_event_appears_once(monkeypatch):
    assert build(monkeypatch, rows(age=200))["singles"] == []
    two = rows(2)
    two[1] = {**two[1], "event": two[0]["event"], "start_utc": two[0]["start_utc"]}
    built = build(monkeypatch, two)
    assert [r["runner"] for r in built["singles"]] == ["1. Runner 0"] and built["multis"]["2"] == []


def test_a_fair_price_covers_commission(monkeypatch):
    found = rows(2)
    found[0].update(p=.5, price=2.0)
    found[1].update(p=.4, price=2.6)
    short, fair = build(monkeypatch, found)["singles"]
    assert (short["needs"], short["fair"], short["back"]) == (2.06, False, 97.5)
    assert (fair["needs"], fair["fair"]) == (2.58, True)


def test_racing_has_its_own_lists_and_a_place_in_the_mixed_multis(monkeypatch):
    dogs = [{**r, "p": r["p"] / 2, "price": round(.95 / r["p"] * 2, 2)} for r in rows(12, sport="GRY")]
    found = rows(25, sport="TENNIS") + dogs
    everything = build(monkeypatch, found)
    assert {r["sport"] for r in everything["singles"]} == {"TENNIS"}
    assert "GRY" in {leg["sport"] for listed in everything["multis"].values() for m in listed for leg in m["legs"]}
    for sport in ("racing", "GRY"):
        assert {r["sport"] for r in build(monkeypatch, found, sport=sport)["singles"]} == {"GRY"}


def test_stars_count_evidence_and_a_multi_needs_every_leg(monkeypatch):
    found = rows(2)
    found[0].update(p=.5, price=2.0)
    found[1].update(p=.45, price=2.6)
    built = build(monkeypatch, found, {"TB1": ({"Runner 1"}, {"Runner 1"})})
    assert [r["stars"] for r in built["singles"]] == [2, 5]
    assert built["favourite"]["runner"] == "2. Runner 1"  # the evidence, not the chance alone
    assert built["multis"]["5"][0]["stars"] == 3  # fresh, settled and a fair combined price


def test_long_shots_sit_in_their_price_band_and_never_repeat_the_pick(monkeypatch):
    built = build(monkeypatch, rows())
    assert {r["runner"] for r in built["long"]["10"]} == {"9. Outsider"} and built["long"]["5"] == built["long"]["20"] == []


class Kept:
    """The two tables the record touches."""
    def __init__(self):
        import sqlite3
        self.conn = sqlite3.connect(":memory:")
        store.create(self.conn)
        self.conn.execute("CREATE TABLE IF NOT EXISTS race_result (market_id TEXT, runner TEXT, status TEXT, recorded_at_utc TEXT)")


def test_lists_are_kept_before_the_start_then_scored(monkeypatch):
    conn = Kept().conn
    monkeypatch.setattr(store, "run", lambda work: work(conn))
    found = [{**r, "p": .5, "price": 1.9} for r in rows(6)]
    monkeypatch.setattr(boards, "entries", lambda c, horizon, *a: found if horizon == "today" else [])
    top20.record(NOW)
    note = json.loads(conn.execute("SELECT note FROM coach_note WHERE ticket_id = 'TOP-2027-01-01'").fetchone()[0])
    assert set(note["singles"]) == {"TB0", "TB1", "TB2", "TB3", "TB4", "TB5"} and note["multis"]["all:2"]
    found = []  # started: no longer listed, so what was kept stands
    top20.record(NOW + timedelta(hours=2))
    assert json.loads(conn.execute("SELECT note FROM coach_note").fetchone()[0]) == note
    conn.executemany("INSERT INTO race_result VALUES (?,?,?,'')", [(f"TB{i}", f"Runner {i}", "WINNER" if i else "LOSER") for i in range(6)])
    scored = top20.score(conn)
    singles = [s for s in scored if s["kind"] == "stars"]
    assert sum(s["bets"] for s in singles) == 6 and sum(s["won"] for s in singles) == 5
    assert any(s["name"] == "racing:2" for s in scored)


def test_what_a_chance_rests_on():
    assert boards._basis("MARKET_ONLY,FORM", "[]") == "Price, box record and starts"
    assert boards._basis("UNFORM", '[{"agent":"TB_FORM","provider":"groq"}]') == "Price, form and AI"
    assert boards._basis("", '[{"agent":"TB_FORM","provider":"rules"},{"agent":"SKEPTIC","provider":"groq"}]') == "Price and form"
    assert boards._basis("", None) == "Price only"


def test_ai_reads_are_spread_over_the_racing_day():
    at = lambda hour: datetime(2027, 1, 1, hour, tzinfo=boards.PERTH)
    early, midday, night = (dispatch.allowed("sport", at(h)) for h in (7, 14, 22))
    assert early == dispatch.EARLY < midday < night == dispatch.STOPS["sport"]
    assert dispatch.allowed("coach", at(7)) == dispatch.STOPS["coach"]


def test_the_prompt_names_the_agent_it_wants_back():
    sheet = {"name": "TB_FORM", "exact_role": "Rates form.", "guiding_method": "Weigh it."}
    assert '{"agents": {"TB_FORM": {"probabilities"' in dispatch.system_prompt([sheet])


def test_big_payouts_fill_even_when_the_likeliest_are_short(monkeypatch):
    short = [{**r, "p": .85, "price": 1.1} for r in rows(20, sport="TENNIS")]
    longer = [{**r, "p": .4, "price": 2.3} for r in rows(12, sport="CRICKET")]
    built = build(monkeypatch, short + longer)
    assert len(built["multis"]["10"]) == len(built["multis"]["20"]) == 20



def test_a_wide_gap_in_the_prices_is_not_value(monkeypatch):
    row = {"market_id": "1", "sport": "GRY", "market_type": "MATCH", "venue": "X", "race_no": "1", "market_name": "",
           "event_start_utc": NOW.strftime(boards.FORMAT), "mids": {"A": 2.7, "B": 3.4, "C": 9.0}}
    monkeypatch.setattr(boards, "latest_prices", lambda *a: {"1": (row, {"A": 2.2, "B": 2.5, "C": 6.0}, row["event_start_utc"])})

    class Empty:
        execute = lambda self, *a: self
        fetchall = lambda self: []
    found = boards.entries(Empty(), "today", NOW, .05, True)[0]
    assert abs(found["p"] - 1 / 2.7) < 1e-9 and found["ev"] < 0
