import urllib.error
from datetime import datetime, timedelta, timezone


import agent_read
import fetcher
import fusion
import hard_gates
import weather

START = datetime(2026, 12, 28, 6, 0, tzinfo=timezone.utc)
CARD = {"runners": [{"selectionId": i, "runnerName": f"{i}. R{i}", "metadata": {
    "CLOTH_NUMBER": str(i), "STALL_DRAW": str(i), "WEIGHT_VALUE": str(54 + i),
    "JOCKEY_NAME": "J", "FORM": str(i) * 3}} for i in (1, 2, 3)]}
PRICES = {1: 2.2, 2: 3.0, 3: 4.0}
RUNNERS = [(1, "a", 2.2), (2, "b", 3.0), (3, "c", 4.0)]


def hourly(rain, wind, past=30):
    """A MET Norway reply; wind is given in km/h and sent in metres a second."""
    steps = [{"time": (START + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00:00Z"),
              "data": {"instant": {"details": {"wind_speed": wind / 3.6}},
                       "next_1_hours": {"details": {"precipitation_amount": rain}}}} for h in range(-past, 10)]
    return lambda url: {"properties": {"timeseries": steps}}


def conditions(rain, wind):
    weather.reset()
    return weather.conditions("Bunbury", START, hourly(rain, wind))


def reader(monkeypatch, sky):
    monkeypatch.delenv("JEDI_ALLOW_STUB", raising=False)
    return agent_read.RacecardReader({"1": CARD}, {"1": "R1 1200m Mdn"}, {"1": sky})


def test_weather_estimate():
    assert (conditions(0, 10)["track"], conditions(0.2, 10)["track"], conditions(1, 10)["track"]) == (
        "GOOD", "SOFT", "HEAVY")
    assert conditions(0, 30)["windy"] and weather.conditions("Nowhere", START) is None


def test_weather_reads_and_the_market_is_not_an_agent(monkeypatch):
    calm = reader(monkeypatch, conditions(0, 10)).read("1", "TB", [1, 2, 3], START)
    assert set(calm.probs) == {"TB_STRUCTURE", "TB_FORM"}
    rough = reader(monkeypatch, conditions(1, 30)).read("1", "TB", [1, 2, 3], START)
    assert rough.probs["WEATHER"][1] > rough.probs["WEATHER"][3] and "PRICE" not in rough.probs
    assert "track_condition" not in rough.features


def test_devig_needs_half_the_field_and_normalises_any_book():
    q, beta = fusion.devig({1: 2.0, 2: 2.0, 3: None, 4: None})
    assert beta == fusion.BETA and q == {1: 0.5, 2: 0.5}
    assert fusion.devig({1: 2.0, 2: None, 3: None}) == (None, 0.0)  # under half priced
    for book in ({1: 4.0, 2: 4.0}, {1: 1.4, 2: 1.4}):  # 0.50 and 1.43
        assert fusion.devig(book)[0] == {1: 0.5, 2: 0.5}


def test_fair_price_averages_the_two_probabilities():
    runner = {"ex": {"availableToBack": [{"price": 2.0, "size": 5}], "availableToLay": [{"price": 10.0, "size": 5}]}}
    assert round(1 / fetcher.fused_price(runner), 3) == 0.3  # (0.5 + 0.1) / 2


def test_price_and_floor_come_from_the_best_back(monkeypatch):
    runners = [(1, "a", 2.6, 2.2), (2, "b", 3.0, 2.9), (3, "c", 4.0, 3.8)]
    t = fetcher.choose("1", "TB", runners, reader(monkeypatch, None), START)
    assert t["fused_price"] == 2.2


def test_skeptic_argues_from_the_market():
    implied, case = agent_read.skeptic_case(3, 0.5, PRICES, PRICES)
    assert 0.2 < implied < 0.3 and "2 of 2 rivals are shorter" in case


def test_unmeasured_slope_and_psi_pass_until_calibration_exists(monkeypatch):
    rough = fetcher.choose("1", "TB", RUNNERS, reader(monkeypatch, conditions(0, 30)), START)
    assert not {"mode", "slope", "psi"} & set(rough["failed"])
    assert "quorum" not in rough["failed"] and "DEGRADED" not in rough["flags"]  # weather is the one shared read
    calm = fetcher.choose("1", "TB", RUNNERS, reader(monkeypatch, None), START)
    assert "quorum" not in calm["failed"] and "DEGRADED" in calm["flags"]
    monkeypatch.setattr(hard_gates, "CALIBRATION_EXISTS", True)
    later = fetcher.choose("1", "TB", RUNNERS, reader(monkeypatch, None), START)
    assert {"mode", "slope", "psi"} <= set(later["failed"])


def test_a_dry_total_short_of_a_day_is_unknown():
    weather.reset()
    short = weather.conditions("Bunbury", START, hourly(0, 10, past=3))
    assert short["track"] == "UNKNOWN" and not short["wet"]


def test_429_backs_off_and_one_call_covers_a_meeting():
    calls = []

    def ok(url):
        calls.append(url)
        return hourly(0, 10)(url)

    def busy(url):
        calls.append(url)
        raise urllib.error.HTTPError(url, 429, "busy", None, None)

    weather.reset()
    weather.conditions("Bunbury", START, ok)
    weather.conditions("Bunbury", START + timedelta(hours=1), ok)
    assert len(calls) == 1
    assert weather.conditions("Ascot", START, busy) is None
    assert weather.conditions("York", START, busy) is None  # not asked again
    assert len(calls) == 2


def test_no_price_reaches_a_model_even_inside_a_record():
    from backend import dispatch
    data = {"get_runner_profile": {"runners": [{"name": "A", "form_record": '{"wins": 2, "sp": 3.1}'}]},
            "other": [{"odds": 2.0, "Bookmaker": "x", "barrier": 4}], "get_live_odds": {"runners": {}}}
    said = str(dispatch.blind(data))
    assert "3.1" not in said and "odds" not in said and "Bookmaker" not in said and "barrier" in said
