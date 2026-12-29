from datetime import datetime, timezone

from backend import boards


def test_hours_keeps_only_events_inside_the_window(monkeypatch):
    def row(market, start):
        return {"market_id": market, "event": market, "sport": "TB" if market == "a" else "NBA", "sports": ["TB"],
                "runner": market, "p": 0.5, "price": 2.5, "start_utc": start, "stale": False,
                "actionable": False, "market_only": True, "soon": False, "ev": 0.0}
    rows = [row("a", "2026-12-29T07:00:00Z"), row("b", "2026-12-29T08:00:00Z"), row("c", "2026-12-30T05:00:00Z")]
    monkeypatch.setattr(boards, "entries", lambda *a: [dict(r) for r in rows])
    monkeypatch.setattr(boards, "unpriced", lambda *a: [])
    now = datetime(2026, 12, 29, 6, 0, tzinfo=timezone.utc)
    all_day = boards.build(None, "today", now, 0.05)["multis"]
    inside = boards.build(None, "today", now, 0.05, hours=20)["multis"]
    assert len(all_day) == 3
    assert [sorted(l["market_id"] for l in m["legs"]) for m in inside] == [["a", "b"]]
