"""Propose, shadow, promote. An agent can only ever propose; promotion happens
here, from scores, and a demotion waits for the owner."""
import json
import uuid
from datetime import datetime, timedelta, timezone

import engine

from backend import sheets, store

MIN_SAMPLE, WINDOW = 100, timedelta(days=14)
RUNNING = ("SHADOW", "WATCH")


def propose(conn, agent, field, value, reason, status="SHADOW"):
    if agent not in sheets.BASE:
        raise ValueError("no such agent")
    value = sheets.check_change(field, value)
    stored = json.dumps(value)
    if conn.execute("SELECT 1 FROM agent_proposal WHERE agent = ? AND field = ? AND value = ? "
                    "AND status = 'SHADOW'", (agent, field, stored)).fetchone():
        raise ValueError("that change is already in shadow")
    proposal_id = uuid.uuid4().hex
    conn.execute("INSERT INTO agent_proposal (proposal_id, agent, field, value, reason, status, made_at_utc) "
                 "VALUES (?,?,?,?,?,?,?)",
                 (proposal_id, agent, field, stored, reason, status, engine.now_utc()))
    return proposal_id


def shadow(active, names, incumbent, user, runners, market_id, cycle):
    """Run a waiting change on the same market, only while under half the day's cap."""
    from backend import dispatch
    for name in names:
        found = store.run(lambda c: store.rows(
            c, "SELECT * FROM agent_proposal WHERE agent = ? AND status IN ('SHADOW','WATCH') "
               "ORDER BY made_at_utc LIMIT 1", (name,)))
        if not found or store.run(lambda c: dispatch.used_today(c, dispatch._clock())) >= dispatch.CAP // 2:
            continue
        proposal = found[0]
        changed = {**active[name], proposal["field"]: json.loads(proposal["value"])}
        answer, _ = dispatch.ask(f"{name}~shadow", "sport", dispatch.chain_for(changed),
                                 dispatch.system_prompt([changed]),
                                 # its own plugin set, so a plugin change is really tried
                                 json.dumps(dispatch.gather([changed], market_id), default=str)[:12000],
                                 dispatch.reads_parser([name], runners), market_id, cycle)
        if answer:
            store.run(lambda c: c.execute(
                "INSERT OR IGNORE INTO shadow_read (proposal_id, market_id, incumbent, challenger, read_at_utc) "
                "VALUES (?,?,?,?,?)", (proposal["proposal_id"], market_id, json.dumps(incumbent[name]),
                                       json.dumps(answer[name]), engine.now_utc())))


def results(conn, proposal_id):
    """(sample, incumbent Brier, challenger Brier) over settled picks both read."""
    pairs = []
    for market_id, old, new in conn.execute(
            "SELECT market_id, incumbent, challenger FROM shadow_read WHERE proposal_id = ?",
            (proposal_id,)).fetchall():
        settled = conn.execute(
            "SELECT t.selection, r.outcome FROM trial_ticket t JOIN trial_result r ON r.ticket_id = t.ticket_id "
            "AND r.superseded_by IS NULL WHERE t.market_id = ? AND r.outcome IN ('WIN','LOSS') "
            "ORDER BY t.ticket_id LIMIT 1", (market_id,)).fetchone()
        if not settled:
            continue
        p_old = json.loads(old)["probabilities"].get(settled[0])
        p_new = json.loads(new)["probabilities"].get(settled[0])
        if p_old is None or p_new is None:
            continue
        won = 1.0 if settled[1] == "WIN" else 0.0
        pairs.append(((p_old - won) ** 2, (p_new - won) ** 2))
    if not pairs:
        return 0, None, None
    return len(pairs), sum(a for a, _ in pairs) / len(pairs), sum(b for _, b in pairs) / len(pairs)


def score(now=None):
    """Promote or reject what has run long enough on enough settled picks."""
    now = now or datetime.now(timezone.utc)

    def decide(conn):
        done = []
        for p in store.rows(conn, "SELECT * FROM agent_proposal WHERE status IN ('SHADOW','WATCH')"):
            made = datetime.strptime(p["made_at_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            sample, incumbent, challenger = results(conn, p["proposal_id"])
            if now - made < WINDOW or sample < MIN_SAMPLE:
                continue
            better = incumbent > 0 and 1 - challenger / incumbent > 0
            if p["status"] == "WATCH":  # the old version against the promoted one
                status = "DEMOTE_PENDING" if better else "CLOSED"
            elif better:
                status = "PROMOTED"
                before = sheets.current(conn, p["agent"]).get(p["field"])
                sheets.new_version(conn, p["agent"], p["field"], json.loads(p["value"]), p["reason"],
                                   engine.now_utc())
                if before:
                    conn.execute(
                        "INSERT INTO agent_proposal (proposal_id, agent, field, value, reason, status, "
                        "made_at_utc) VALUES (?,?,?,?,?,'WATCH',?)",
                        (uuid.uuid4().hex, p["agent"], p["field"], json.dumps(before),
                         "Previous version, watched against the new one", engine.now_utc()))
            else:
                status = "REJECTED"
            conn.execute("UPDATE agent_proposal SET status = ? WHERE proposal_id = ?", (status, p["proposal_id"]))
            done.append((p["agent"], status))
        return done

    return store.run(decide)
