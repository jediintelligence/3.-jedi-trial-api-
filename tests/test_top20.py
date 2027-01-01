from datetime import datetime, timedelta, timezone

from backend import boards, dispatch

NOW = datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc)


def rows(n=30, age=5):
    at = lambda m: (NOW + timedelta(minutes=m)).strftime(boards.FORMAT)
    return [{"market_id": f"1.{i}", "sport": "TB", "event": f"R{i}", "runner": f"Runner {i}", "start_utc": at(60 + i),
             "priced_utc": at(-age), "p": .9 - i * .02, "price": round(.95 / (.9 - i * .02), 2), "basis": "Price only"} for i in range(n)]


def build(monkeypatch, found):
    monkeypatch.setattr(boards, "entries", lambda conn, horizon, *a: found if horizon == "today" else [])
    monkeypatch.setattr(boards, "proof", lambda conn: [])
    return boards.top(None, NOW, .05)


def test_twenty_of_each_strictly_by_chance(monkeypatch):
    built = build(monkeypatch, rows())
    for listed in (built["singles"], *built["multis"].values()):
        chances = [r["p"] for r in listed]
        assert len(listed) == 20 and chances == sorted(chances, reverse=True)
    assert built["singles"][0]["runner"] == "Runner 0"
    for least, listed in built["multis"].items():
        for m in listed:
            p = 1
            for leg in m["legs"]:
                p *= leg["p"]
            assert abs(p - m["p"]) < 1e-9 and m["price"] >= int(least) and 2 <= len(m["legs"]) <= 4
            assert len({leg["event"] for leg in m["legs"]}) == len(m["legs"])


def test_an_old_price_is_left_out_and_an_event_appears_once(monkeypatch):
    assert build(monkeypatch, rows(age=200))["singles"] == []
    two = rows(2)
    two[1] = {**two[1], "event": two[0]["event"], "start_utc": two[0]["start_utc"]}
    built = build(monkeypatch, two)
    assert [r["runner"] for r in built["singles"]] == ["Runner 0"] and built["multis"]["2"] == []


def test_a_fair_price_covers_commission(monkeypatch):
    found = rows(2)
    found[0].update(p=.5, price=2.0)
    found[1].update(p=.4, price=2.6)
    short, fair = build(monkeypatch, found)["singles"]
    assert (short["needs"], short["fair"], fair["needs"], fair["fair"]) == (2.06, False, 2.58, True)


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
