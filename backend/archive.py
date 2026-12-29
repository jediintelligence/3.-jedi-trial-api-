"""Private paper records. Reuse normalized quote_history, never copy provider payloads."""
from backend import store


def capture(conn):
    conn.execute("""
        INSERT OR IGNORE INTO paper_pick
        SELECT t.ticket_id,t.market_id,m.sport,t.selection,t.selection_source,t.price_taken,
               t.lock_time_utc,t.event_start_utc
        FROM trial_ticket t JOIN display_market m ON m.market_id=t.market_id
        WHERE t.chain_seq IS NOT NULL AND t.lock_time_utc IS NOT NULL AND coalesce(t.stub,0)=0
        AND NOT EXISTS (SELECT 1 FROM paper_pick p WHERE p.ticket_id=t.ticket_id)""")
    conn.execute("""
        INSERT OR IGNORE INTO paper_outcome
        SELECT p.ticket_id,'exchange',r.recorded_at_utc,r.status
        FROM paper_pick p JOIN race_result r ON r.market_id=p.market_id AND r.runner=p.selection
        WHERE r.recorded_at_utc>=p.locked_utc""")
    conn.execute("""
        INSERT OR IGNORE INTO paper_outcome
        SELECT p.ticket_id,'confirmed',r.confirmed_at_utc,r.outcome
        FROM paper_pick p JOIN trial_result r ON r.ticket_id=p.ticket_id
        WHERE r.confirm_status='CONFIRMED' AND r.confirmed_at_utc>=p.locked_utc""")


def counts(conn):
    return store.rows(conn, """SELECT (SELECT count(*) FROM quote_history) AS prices,
        (SELECT count(*) FROM paper_pick) AS picks,
        (SELECT count(DISTINCT ticket_id) FROM paper_outcome) AS resulted,
        (SELECT count(*) FROM history_pick) AS history,
        (SELECT count(*) FROM afl_forecast) AS afl""")[0]
