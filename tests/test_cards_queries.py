import views


def test_attach_matches_the_one_at_a_time_lookups():
    import sqlite3
    from backend import form_model, last_call
    c = sqlite3.connect(":memory:")
    c.executescript("""
      CREATE TABLE market(market_id, event_start_utc);
      CREATE TABLE quote_history(market_id, runner, price, fetched_at_utc);
      CREATE TABLE history_pick(market_id, runner, chance);
      CREATE TABLE scratching(market_id, runner, detected_at_utc);
      CREATE TABLE agent_veto(market_id, runner, at_utc, reason);
      INSERT INTO market VALUES ('a','2999-01-01'),('b','2000-01-01'),('c','2999-01-01');
      INSERT INTO quote_history VALUES ('a','x',3.0,'2'),('a','x',2.0,'1'),('b','y',5.0,'1');
      INSERT INTO history_pick VALUES ('a','x',0.4),('c','z',0.2);
      INSERT INTO scratching VALUES ('a','x','2500-01-01');
      INSERT INTO agent_veto VALUES ('c','z','2500-01-01','Veto reason');
    """)
    rows = [{"market_id": m, "selection": s, "lock_time_utc": "2000-01-02", "event_start_utc": e,
             "gates_failed": None, "gates_pick": None, "gates_flags": None, "stub": 0}
            for m, s, e in (("a", "x", "2999-01-01"), ("b", "y", "2000-01-03"), ("c", "z", "2999-01-01"))]
    seen = []
    c.set_trace_callback(seen.append)
    gate, views._gate_line = views._gate_line, lambda row: None
    try:
        views._attach(c, rows, "2026-01-01")
    finally:
        views._gate_line = gate
    c.set_trace_callback(None)
    assert len(seen) == 4
    assert [r["points"] for r in rows] == [[2.0, 3.0], [], []]
    for r in rows:
        assert r["pulled"] == last_call.pulled(c, r)
        assert r["history_pick"] == form_model.saved(c, r["market_id"])
