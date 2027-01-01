"""Tickets outside racing. No AI read: the gates are price arithmetic only."""
import json
import math

import fusion
import hard_gates

FLAG = "MARKET_ONLY"
# The three gates that need no AI. The other six are skipped, and every screen says so.
RUN = ("mode", "band", "fresh")
SKIPPED = tuple(name for name, _ in hard_gates.GATES if name not in RUN)
NAMES = {"mode": "Mode", "quorum": "Quorum", "slope": "Slope", "psi": "PSI", "band": "Band", "fresh": "Fresh",
         "veto": "Veto", "skeptic": "Skeptic", "coverage": "Coverage"}


# A pass that nothing has measured never reads as a plain pass.
FLAGGED = {"mode": "PASS, flagged, uncalibrated", "slope": "PASS, flagged, unmeasured",
           "psi": "PASS, flagged, unmeasured", "veto": "PASS, flagged, unmeasured"}


def verdict(name, out):
    if name in out:
        return f"{NAMES[name]} FAIL"
    soft = not hard_gates.CALIBRATION_EXISTS and name in FLAGGED
    return f"{NAMES[name]} {FLAGGED[name] if soft else 'PASS'}"


def footer(names, out):
    """How many of the passes are not measurements."""
    soft = [NAMES[n] for n in names if n in FLAGGED and n not in out and not hard_gates.CALIBRATION_EXISTS]
    return f" Passed flagged, unmeasured or uncalibrated: {', '.join(soft)}." if soft else ""


def line(failed, flags=""):
    """What was run, what was not. Never a bare count."""
    out = (failed or "").split(",")
    ran = "; ".join(verdict(g, out) for g in RUN)
    return (f"{len(RUN)} of {len(hard_gates.GATES)}, AI layer absent. Run: {ran}. "
            f"Skipped: {', '.join(NAMES[g] for g in SKIPPED)}. "
            f"Also checked: Separation {'FAIL' if 'separation' in out else 'PASS'}"
            f"{', Fair price FAIL' if 'value' in out else ''}"
            f"{', price below floor (flagged)' if 'BELOW_FLOOR' in (flags or '') else ''}."
            f"{' Box and starts checked against past results.' if 'FORM' in (flags or '') else ''}"
            f"{footer(RUN, out)}")


def model_line(sport, failed, flags="", agents="[]"):
    """A racing ticket that had reads: all nine gates, and what backed them."""
    out = (failed or "").split(",")
    ran = "; ".join(verdict(name, out) for name, _ in hard_gates.GATES)
    used = json.loads(agents or "[]")
    backed = ", ".join(f"{a['agent']} v{a['version']} ({a['provider']})" for a in used) or "racecard rules"
    notes = footer([name for name, _ in hard_gates.GATES], out)
    extra = "".join(f", {name} FAIL" for name in ("separation", "floor", "value") if name in out)
    return (f"9 of 9 run, model-backed by {backed}. {ran}{extra}"
            f"{', price below floor (flagged)' if 'BELOW_FLOOR' in (flags or '') else ''}.{notes}")


def gates(prices, runner, age=0, mids=None):
    """The share the market gives this runner, on the back/lay mid where one is
    held, and whether it passes. The floor is judged against the back price."""
    mids = mids or prices
    p = (1 / mids[runner]) / sum(1 / v for v in mids.values())
    failed = []
    if not dict(hard_gates.GATES)["mode"]({"mode_ok": not hard_gates.CALIBRATION_EXISTS}):
        failed.append("mode")
    if not hard_gates.BAND[0] <= p <= hard_gates.BAND[1]:
        failed.append("band")
    if not 0 <= age <= hard_gates.FRESH_SECONDS:
        failed.append("fresh")
    if len(prices) < 2 or p * len(prices) < fusion.separation_needed(len(prices)):
        failed.append("separation")
    floor = math.ceil(100 / p) / 100
    flags = [FLAG] + (["BELOW_FLOOR"] if prices[runner] < floor else [])
    return {"p": round(p, 4), "floor": floor, "failed": failed, "flags": flags}


def write_all(conn, favourites, stamp):
    """Each market's favourite as a real ticket, in one batch. A locked one is left alone."""
    locked = {r[0] for r in conn.execute("SELECT ticket_id FROM trial_ticket WHERE chain_seq IS NOT NULL").fetchall()}
    tickets, quotes = [], []
    for market_id, market_type, prices, mids in favourites:
        if len(prices) < 2 or f"BF-{market_id}" in locked:
            continue
        runner = min(prices, key=lambda r: (prices[r], r))
        found = gates(prices, runner, mids=mids)
        tickets.append((f"BF-{market_id}", market_id, market_type, runner, fusion.PAPER_STAKE, found["p"],
                        found["floor"], ",".join(found["failed"]), runner, ",".join(found["flags"])))
        quotes.append((f"BF-{market_id}", prices[runner], stamp))
    conn.executemany(
        "INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, selection, stake, "
        "selection_source, confidence, floor_price, stub, gates_failed, gates_pick, gates_flags, agents) "
        "VALUES (?,?,?,'betfair_au',?,?,'FAVOURITE',?,?,0,?,?,?,'[]') ON CONFLICT(ticket_id) DO UPDATE SET "
        "selection = excluded.selection, stake = excluded.stake, confidence = excluded.confidence, floor_price = excluded.floor_price, "
        "gates_failed = excluded.gates_failed, gates_pick = excluded.gates_pick, gates_flags = excluded.gates_flags "
        "WHERE trial_ticket.chain_seq IS NULL", tickets)
    conn.executemany("INSERT OR REPLACE INTO quote VALUES (?, ?, ?)", quotes)
