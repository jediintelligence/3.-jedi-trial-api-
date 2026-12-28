"""Tickets outside racing. No AI read: the gates are price arithmetic only."""
import math

import fusion
import hard_gates

FLAG = "MARKET_ONLY"
# The AI gates do not apply. These are the ones that need nothing but prices.
APPLIES = ("band", "fresh")


def gates(prices, runner, age=0):
    """The share the market gives this runner, and whether it passes."""
    p = (1 / prices[runner]) / sum(1 / v for v in prices.values())
    failed = []
    if not hard_gates.BAND[0] <= p <= hard_gates.BAND[1]:
        failed.append("band")
    if not 0 <= age <= hard_gates.FRESH_SECONDS:
        failed.append("fresh")
    if len(prices) < 2 or p * len(prices) < fusion.separation_needed(len(prices)):
        failed.append("separation")
    floor = math.ceil(100 / p) / 100
    flags = [FLAG] + (["BELOW_FLOOR"] if prices[runner] < floor else [])
    return {"p": round(p, 4), "floor": floor, "failed": failed, "flags": flags}


def write(conn, market_id, market_type, prices, stamp):
    """The market's favourite as a real ticket. A locked one is left alone."""
    if len(prices) < 2:
        return
    runner = min(prices, key=lambda r: (prices[r], r))
    found = gates(prices, runner)
    changed = conn.execute(
        "INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, "
        "selection_source, confidence, floor_price, stub, gates_failed, gates_pick, gates_flags, agents) "
        "VALUES (?,?,?,'betfair_au',?,?,'FAVOURITE',?,?,0,?,?,?,'[]') ON CONFLICT(ticket_id) DO UPDATE SET "
        "selection = excluded.selection, confidence = excluded.confidence, floor_price = excluded.floor_price, "
        "gates_failed = excluded.gates_failed, gates_pick = excluded.gates_pick, gates_flags = excluded.gates_flags "
        "WHERE trial_ticket.chain_seq IS NULL",
        (f"BF-{market_id}", market_id, market_type, runner, fusion.PAPER_STAKE, found["p"], found["floor"],
         ",".join(found["failed"]), runner, ",".join(found["flags"]))).rowcount
    if changed:
        conn.execute("INSERT OR REPLACE INTO quote VALUES (?, ?, ?)", (f"BF-{market_id}", prices[runner], stamp))
