import engine


def test_engine_self_tests(monkeypatch):
    # The engine's own checks treat January 2027 as next month, so they run as of December 2026.
    monkeypatch.setattr(engine, "month_utc", lambda: "2026-12")
    engine.run_tests()


def test_winning_multi():
    legs = [{"outcome": "WIN", "odds": 2.5}, {"outcome": "WIN", "odds": 2.0}]
    assert engine.settle_multi(legs, stake=10.0)["return"] == 50.00
    # net_price 1 + (5.0 - 1) * 0.95 = 4.80
    assert engine.settle_multi(legs, stake=10.0, commission_rate=0.05)["return"] == 48.00


def test_all_void_multi_returns_stake():
    legs = [{"outcome": "VOID", "odds": 2.0, "void_reason": "ABANDONED"}] * 2
    result = engine.settle_multi(legs, stake=25.0)
    assert (result["outcome"], result["return"], result["net"]) == ("VOID", 25.0, 0.0)
