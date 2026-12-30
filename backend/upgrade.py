"""Propose, shadow, score. An agent can only ever propose. The owner chose
automatic upgrades: a method or plug-in change that is clearly better on enough
settled races is applied, then watched and put back if it turns out worse.
Weights, and anything that cannot be scored, still wait for the owner."""
import json
import uuid
from datetime import datetime, timedelta, timezone

import engine

from backend import evidence, sheets, store

MIN_SAMPLE, WINDOW = 100, timedelta(days=14)
RUNNING = ("SHADOW", "WATCH")
MANUAL = "PENDING MANUAL"
# These give no probabilities a model can be scored on, and a weight changes none.
UNSCORABLE = ("COACH", "SCRATCHINGS", "PRICE")
AUTOMATIC = ("guiding_method", "plugins")


def propose(conn, agent, field, value, reason, status=None):
    if agent not in sheets.BASE:
        raise ValueError("no such agent")
    value = sheets.check_change(field, value)
    if (field == "plugins" and sheets.BASE[agent]["scope"] != "SHARED"
            and set(value).intersection({"get_live_odds", "get_ledger_row", "run_price_blockers", "get_gate_results"})):
        raise ValueError("a sport agent may not see prices")
    status = status or (MANUAL if agent in UNSCORABLE or field == "weight" else "SHADOW")
    stored = json.dumps(value)
    if conn.execute("SELECT 1 FROM agent_proposal WHERE agent = ? AND field = ? AND value = ? "
                    "AND status IN ('SHADOW','PENDING MANUAL')", (agent, field, stored)).fetchone():
        raise ValueError("that change is already in shadow")
    proposal_id = uuid.uuid4().hex
    conn.execute("INSERT INTO agent_proposal (proposal_id, agent, field, value, reason, status, made_at_utc) "
                 "VALUES (?,?,?,?,?,?,?)",
                 (proposal_id, agent, field, stored, reason, status, engine.now_utc()))
    return proposal_id


def shadow(active, names, incumbent, runners, market_id, cycle):
    """Run a waiting change on the same market, only while under half the day's cap."""
    from backend import dispatch
    for name in names:
        found = store.run(lambda c: store.rows(
            c, "SELECT * FROM agent_proposal WHERE agent = ? AND status IN ('SHADOW','WATCH') "
               "ORDER BY made_at_utc LIMIT 1", (name,)))
        if not found or store.run(lambda c: dispatch.used_today(c, dispatch._clock())) >= dispatch.CAP // 2:
            continue
        proposal = found[0]
        # One read per race is kept (the table holds one row per race), so a race
        # already read is not asked again: a repeat call spends the free daily cap for nothing.
        if store.run(lambda c: c.execute("SELECT 1 FROM shadow_read WHERE proposal_id = ? AND market_id = ?",
                                         (proposal["proposal_id"], market_id)).fetchone()):
            continue
        changed = {**active[name], proposal["field"]: json.loads(proposal["value"])}
        answer, _, _ = dispatch.ask(f"{name}~shadow", changed["model_role"], dispatch.chain_for(changed),
                                 dispatch.system_prompt([changed]),
                                 # its own plugin set, so a plugin change is really tried
                                 json.dumps({"runners": sorted(runners),
                                             "data": dispatch.still_in(
                                                 dispatch.blind(dispatch.gather([changed], market_id)), runners)}, default=str)[:12000],
                                 dispatch.reads_parser([name], runners), market_id, cycle)
        if answer:
            store.run(lambda c: c.execute(
                "INSERT OR IGNORE INTO shadow_read (proposal_id, market_id, incumbent, challenger, read_at_utc) "
                "VALUES (?,?,?,?,?)", (proposal["proposal_id"], market_id, json.dumps(incumbent[name]),
                                       json.dumps(answer[name]), engine.now_utc())))


def paired(conn, proposal_id):
    """[(incumbent Brier, challenger Brier)] over every runner, for each race with a
    known winner that both read."""
    pairs = []
    for market_id, old, new in conn.execute(
            "SELECT market_id, incumbent, challenger FROM shadow_read WHERE proposal_id = ?",
            (proposal_id,)).fetchall():
        winner = evidence.winner_of(conn, market_id)
        if not winner:
            continue
        p_old, p_new = json.loads(old)["probabilities"], json.loads(new)["probabilities"]
        if set(p_old) != set(p_new) or winner not in p_old:
            continue
        pairs.append((evidence.brier(p_old, winner), evidence.brier(p_new, winner)))
    return pairs


def results(conn, proposal_id):
    """(sample, incumbent Brier, challenger Brier)."""
    pairs = paired(conn, proposal_id)
    if not pairs:
        return 0, None, None
    return len(pairs), sum(a for a, _ in pairs) / len(pairs), sum(b for _, b in pairs) / len(pairs)


def gain(pairs):
    """(mean improvement, low end of its 95% interval). Positive favours the challenger."""
    d = [a - b for a, b in pairs]
    mean = sum(d) / len(d)
    spread = sum((x - mean) ** 2 for x in d) / max(len(d) - 1, 1)
    return mean, mean - 1.96 * (spread / len(d)) ** 0.5


def apply(conn, p, reverting=False):
    """Put a change that has proved itself into force, and watch what it replaced."""
    now = engine.now_utc()
    before = sheets.current(conn, p["agent"]).get(p["field"])
    text = (f"{'Put back' if reverting else 'Promoted'} automatically at {now}: "
            f"{p['field']} ({p['reason']}); {record(conn, p['proposal_id'])}")
    sheets.new_version(conn, p["agent"], p["field"], json.loads(p["value"]), text, now)
    if not reverting and before:
        conn.execute("INSERT INTO agent_proposal (proposal_id, agent, field, value, reason, status, made_at_utc) "
                     "VALUES (?,?,?,?,?,'WATCH',?)", (uuid.uuid4().hex, p["agent"], p["field"],
                                                      json.dumps(before), "Previous version, watched", now))
    sheets.record_decision(conn, p["agent"], text, now)


def score(now=None):
    """Sort what has run long enough on enough races."""
    now = now or datetime.now(timezone.utc)

    def decide(conn):
        done = []
        for p in store.rows(conn, "SELECT * FROM agent_proposal WHERE status IN ('SHADOW','WATCH')"):
            made = datetime.strptime(p["made_at_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            pairs = paired(conn, p["proposal_id"])
            if now - made >= WINDOW and not pairs and p["status"] == "SHADOW":
                status = MANUAL
            elif now - made < WINDOW or len(pairs) < MIN_SAMPLE:
                continue
            else:
                mean, low = gain(pairs)
                if p["status"] == "WATCH":  # the old version against the promoted one
                    status = "DEMOTE_PENDING" if low > 0 else "CLOSED"
                    if low > 0 and p["field"] in AUTOMATIC:
                        apply(conn, p, reverting=True)
                        status = "REVERTED"
                elif low > 0:
                    status = MANUAL
                    if p["field"] in AUTOMATIC and p["agent"] not in UNSCORABLE:
                        apply(conn, p)
                        status = "PROMOTED"
                elif mean <= 0:
                    status = "REJECTED"
                else:
                    continue  # ahead, but not clearly: keep collecting
            conn.execute("UPDATE agent_proposal SET status = ? WHERE proposal_id = ?", (status, p["proposal_id"]))
            done.append((p["agent"], status))
        return done

    return store.run(decide)


def record(conn, proposal_id):
    sample, incumbent, challenger = results(conn, proposal_id)
    reads = conn.execute("SELECT COUNT(*) FROM shadow_read WHERE proposal_id = ?", (proposal_id,)).fetchone()[0]
    scores = f", Brier {incumbent:.4f} now and {challenger:.4f} changed" if sample else ""
    return f"{reads} shadow reads, {sample} settled picks scored{scores}"


def decide_by_hand(conn, proposal_id, promote, member):
    """The owner's call on a change that could not be scored. Returns the version in force."""
    found = store.rows(conn, "SELECT * FROM agent_proposal WHERE proposal_id = ? AND status = ?",
                       (proposal_id, MANUAL))
    if not found:
        raise ValueError("that change is not waiting for you")
    p, now = found[0], engine.now_utc()
    text = (f"{'Promoted' if promote else 'Binned'} by hand by {member} at {now}: "
            f"{p['field']} ({p['reason']}); {record(conn, proposal_id)}")
    if promote:
        before = sheets.current(conn, p["agent"]).get(p["field"])
        scored = results(conn, proposal_id)[0]
        sheets.new_version(conn, p["agent"], p["field"], json.loads(p["value"]), text, now)
        if scored and before:  # the version just replaced is watched against the new one
            conn.execute("INSERT INTO agent_proposal (proposal_id, agent, field, value, reason, status, made_at_utc) "
                         "VALUES (?,?,?,?,?,'WATCH',?)", (uuid.uuid4().hex, p["agent"], p["field"],
                                                          json.dumps(before), "Previous version, watched", now))
    sheets.record_decision(conn, p["agent"], text, now)
    conn.execute("UPDATE agent_proposal SET status = ? WHERE proposal_id = ?",
                 ("PROMOTED" if promote else "BINNED", proposal_id))
    return sheets.current(conn, p["agent"])["version"]
