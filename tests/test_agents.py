from datetime import datetime, timedelta, timezone

import agent_read
import fetcher
import hard_gates
import weather

START = datetime(2026, 12, 28, 6, 0, tzinfo=timezone.utc)
CARD = {"runners": [{"selectionId": i, "runnerName": f"{i}. R{i}", "metadata": {
    "CLOTH_NUMBER": str(i), "STALL_DRAW": str(i), "WEIGHT_VALUE": str(54 + i),
    "JOCKEY_NAME": "J", "FORM": str(i) * 3}} for i in (1, 2, 3)]}
PRICES = {1: 2.2, 2: 3.0, 3: 4.0}
RUNNERS = [(1, "a", 2.2), (2, "b", 3.0), (3, "c", 4.0)]


def hourly(rain, wind):
    times = [(START - timedelta(hours=30) + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00") for h in range(40)]
    return lambda url: {"hourly": {"time": times, "precipitation": [rain] * 40, "wind_speed_10m": [wind] * 40}}


def conditions(rain, wind):
    weather._cache.clear()
    return weather.conditions("Bunbury", START, hourly(rain, wind))


def reader(monkeypatch, sky):
    monkeypatch.delenv("JEDI_ALLOW_STUB", raising=False)
    return agent_read.RacecardReader({"1": CARD}, {"1": "R1 1200m Mdn"}, {"1": PRICES}, {"1": sky})


def test_weather_estimate():
    assert (conditions(0, 10)["track"], conditions(0.2, 10)["track"], conditions(1, 10)["track"]) == (
        "GOOD", "SOFT", "HEAVY")
    assert conditions(0, 30)["windy"] and weather.conditions("Nowhere", START) is None


def test_price_and_weather_reads(monkeypatch):
    calm = reader(monkeypatch, conditions(0, 10)).read("1", "TB", [1, 2, 3], START)
    assert "WEATHER" not in calm.probs and abs(sum(calm.probs["PRICE"].values()) - 1) < 1e-9
    rough = reader(monkeypatch, conditions(1, 30)).read("1", "TB", [1, 2, 3], START)
    assert rough.probs["WEATHER"][1] > rough.probs["WEATHER"][3]
    assert "track_condition" not in rough.features
    assert agent_read.price_read({1: 2.5, 2: None, 3: 4.0}) is None


def test_skeptic_argues_from_the_market():
    implied, case = agent_read.skeptic_case(3, 0.5, PRICES)
    assert 0.2 < implied < 0.3 and "2 of 2 rivals are shorter" in case


def test_quorum_needs_weather_and_uncalibrated_passes_mode(monkeypatch):
    calm = fetcher.choose("1", "TB", RUNNERS, reader(monkeypatch, conditions(0, 10)), START)
    rough = fetcher.choose("1", "TB", RUNNERS, reader(monkeypatch, conditions(0, 30)), START)
    assert "quorum" in calm["failed"] and "quorum" not in rough["failed"]
    assert "mode" not in rough["failed"] and {"slope", "psi"} <= set(rough["failed"])
    assert rough["source"] == "FAVOURITE" and rough["checked"] and rough["case"]
    monkeypatch.setattr(hard_gates, "CALIBRATION_EXISTS", True)
    assert "mode" in fetcher.choose("1", "TB", RUNNERS, reader(monkeypatch, None), START)["failed"]
