import pytest

from backend import ready


@pytest.fixture(autouse=True)
def live(monkeypatch):
    monkeypatch.setenv("RENDER", "1")
    clock = {"t": 1000.0}
    monkeypatch.setattr(ready, "_clock", lambda: clock["t"])
    ready.expire()
    ready._asked.clear()
    behind = []
    monkeypatch.setattr(ready, "_behind", lambda key, build: behind.append((key, build)))
    yield clock, behind
    ready.expire()


def counted():
    made = []
    return made, lambda: (made.append(1), {"n": len(made)})[1]


def test_a_copy_is_sent_at_once_and_renewed_behind_it(live):
    clock, behind = live
    made, build = counted()
    assert ready.serve(("x",), build) == {"n": 1} == ready.serve(("x",), build)
    assert not behind
    clock["t"] += ready.FRESH + 1
    assert ready.serve(("x",), build) == {"n": 1} and len(behind) == 1
    clock["t"] += ready.KEEP
    assert ready.serve(("x",), build) == {"n": 2}  # too old to send


def test_a_change_drops_every_copy_even_one_being_made(live):
    made, build = counted()
    ready.serve(("x",), build)
    ready.expire()
    assert ready.serve(("x",), build) == {"n": 2}
    ready._make(("y",), lambda: ready.expire() or {"old": True})
    assert ("y",) not in ready._held


def test_a_race_that_has_started_is_never_sent(live):
    old, new = {"start_utc": "2020-01-01T00:00:00Z"}, {"start_utc": "2999-01-01T00:00:00Z"}
    found = ready.without_started({"singles": [old, new], "multis": {"5": [{"legs": [new, old]}, {"legs": [new, new]}]},
                                   "long": {"3": [old]}, "score": [1], "favourite": new})
    assert found["singles"] == [new] and found["long"] == {"3": []} and found["score"] == [1]
    assert found["multis"]["5"] == [{"legs": [new, new]}]
    made, build = counted()
    build_ = lambda: {**build(), "favourite": old}
    ready.serve(("top",), build_)
    ready.serve(("top",), build_)
    assert len(made) == 2  # its headline pick has started, so it is made again


def test_only_what_people_look_at_is_kept_warm(live):
    clock, behind = live
    _, build = counted()
    ready.serve(("x",), build)
    clock["t"] += ready.KEEP / 2 + 1
    ready.warm(((("front",), build),))
    assert [k for k, _ in behind] == [("front",), ("x",)]
    behind.clear()
    clock["t"] += ready.WANTED
    ready.warm()
    assert behind == []


def test_screens_build_without_the_request():
    from backend import api, product
    import db
    db.init_db()
    assert "singles" in product.board_data() and "plan" in api.scores_data() and api.overview_data()["owner"] is False
