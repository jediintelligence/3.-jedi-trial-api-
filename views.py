"""Read-only endpoints and the static app shell. Nothing here writes."""
import hashlib
import os
import time
from pathlib import Path

from flask import Blueprint, jsonify, send_from_directory, request

from operators import BY_ID

import db
import engine
import hard_gates
import locker
import probe
import scheduler
from backend import form_model, history, market_only, racing_authorities
from backend import last_call

STATIC = Path(__file__).parent / "static"
SHELL_FILES = ("index.html", "app.css", "app.js", "sw.js", "manifest.json",
               "icon-192.png", "icon-512.png", "glove.webp", "inter.woff2", "cormorant.woff2", "cinzel.woff2", "condensed.woff2", "hero-harness.webp", "head-horse.webp", "head-greyhound.webp",
               "t-hero.webp", "t-card.webp", "t-horse.webp", "t-hound.webp", "t-mark.webp", "t-side-l.webp", "t-side-r.webp", "plate.webp", "JEDI.apk", "hero-card.webp",
               "hero-ledger.webp", "hero-horse.webp", "hero-greyhound.webp", "hero-arena.webp")
# Served without a token: none of these carries data.
PUBLIC_PATHS = frozenset({"/", "/health"} | {f"/{name}" for name in SHELL_FILES})

views = Blueprint("views", __name__)


def _rows(conn, sql, args=()):
    cur = conn.execute(sql, args)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def _read(query):
    conn = db.connect()
    try:
        return query(conn)
    finally:
        conn.close()


CARD_SQL = """SELECT t.ticket_id, t.selection, t.price_taken, t.market_id, m.sport,
    t.market_type, t.operator_id, t.stake, t.lock_time_utc,
    COALESCE(t.event_start_utc, m.event_start_utc) AS event_start_utc,
    t.lock_hash, t.selection_source, m.venue, m.race_no, m.market_name,
    t.confidence, t.floor_price, t.stub, t.gates_failed, t.gates_pick,
    t.gates_flags, t.closing_price, t.agents, t.veto_reason, q.fused_price AS price, q.fetched_at_utc
    FROM trial_ticket t JOIN display_market m ON m.market_id = t.market_id
    LEFT JOIN quote q ON q.ticket_id = t.ticket_id"""
OPEN = """ WHERE NOT EXISTS (SELECT 1 FROM trial_result r
    WHERE r.ticket_id = t.ticket_id AND r.superseded_by IS NULL)"""


def _gate_line(row):
    if market_only.FLAG in (row.get("gates_flags") or ""):
        row["gate_line"] = market_only.line(row["gates_failed"], row["gates_flags"])
    elif row.get("selection_source") == "FUSION" and row.get("gates_failed") is not None:
        row["gate_line"] = market_only.model_line(row["sport"], row["gates_failed"], row["gates_flags"], row["agents"])


def price_lines(conn, market_id):
    """{runner: [price, ...]} oldest first, one point per fetch cycle."""
    lines = {}
    for runner, price in conn.execute(
            "SELECT runner, price FROM quote_history WHERE market_id = ? ORDER BY fetched_at_utc",
            (market_id,)).fetchall():
        lines.setdefault(runner, []).append(price)
    return lines


def verify_chain(conn):
    """Recompute every stored hash. status is EMPTY, VERIFIED or BROKEN."""
    bad, previous = [], engine.GENESIS_HASH
    locked = _rows(conn, "SELECT * FROM trial_ticket WHERE chain_seq IS NOT NULL ORDER BY chain_seq")
    for seq, t in enumerate(locked, 1):
        expected = engine.sha256(
            f"{t['ticket_id']}|{t['selection']}|{t['market_id']}|{t['operator_id']}|"
            f"{t['price_taken']:.2f}|{t['stake']:.2f}|{t['lock_time_utc']}|{previous}")
        if t["chain_seq"] != seq or t["prev_hash"] != previous or t["lock_hash"] != expected:
            bad.append(f"ticket {t['ticket_id']}")
        previous = t["lock_hash"]
    results = _rows(conn, """SELECT r.*, t.lock_hash FROM trial_result r
        JOIN trial_ticket t ON t.ticket_id = r.ticket_id""")
    for r in results:
        # Multi settlements hash their legs differently; only singles are recomputed.
        own = conn.execute("SELECT member_id, confirmed_at_utc, confirm_hash FROM self_confirm "
                           "WHERE result_id = ?", (r["result_id"],)).fetchone()
        if own and own[2] != engine.sha256(f"{r['settlement_hash']}|{own[0]}|{own[1]}"):
            bad.append(f"self-confirmation {r['result_id']}")
        legs = conn.execute("SELECT 1 FROM ticket_leg WHERE ticket_id = ?", (r["ticket_id"],)).fetchone()
        if not legs:
            expected = engine.sha256(
                f"{r['lock_hash']}|{r['outcome']}|{r['official_source_url']}|"
                f"{r['entered_by']}|{r['entered_at_utc']}")
            if r["settlement_hash"] != expected:
                bad.append(f"result {r['result_id']}")
        if r["confirm_status"] == "CONFIRMED":
            expected = engine.sha256(
                f"{r['settlement_hash']}|{r['confirmed_by']}|{r['confirmed_at_utc']}")
            if r["confirm_hash"] != expected:
                bad.append(f"confirmation {r['result_id']}")
    status = "BROKEN" if bad else "VERIFIED" if locked else "EMPTY"
    return {"status": status, "tickets_checked": len(locked),
            "results_checked": len(results), "failures": bad,
            "not_covered": "multi settlement hashes"}


@views.after_app_request
def stub_header(response):
    """Tells the app to show its STUB badge."""
    if request.path != "/health" and hard_gates.stub_allowed():
        response.headers["X-JEDI-Stub"] = "1"
    elif request.path != "/health" and not hard_gates.CALIBRATION_EXISTS:
        response.headers["X-JEDI-Uncalibrated"] = "1"
    return response


@views.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@views.get("/<any(%s):name>" % ",".join(f'"{n}"' for n in SHELL_FILES))
def shell_file(name):
    if name.endswith(".apk"):
        return send_from_directory(STATIC, name, as_attachment=True,
                                   mimetype="application/vnd.android.package-archive")
    response = send_from_directory(STATIC, name)
    response.headers["Cache-Control"] = "no-cache"
    return response


def _governor_due(conn, now_epoch):
    """Whether the loop would fetch now: engine.py's governor and the pacing. Reads only."""
    used, budget, last_reset, last_poll, hard_stop = conn.execute(
        "SELECT daily_cycles_used, daily_budget, last_reset_date_utc, last_poll_epoch, hard_stop "
        "FROM quote_governor WHERE id = 1").fetchone()
    if last_reset != engine.today_utc():
        used = 0
    allowed = not hard_stop and used < budget and (not last_poll or now_epoch - last_poll >= 1800)
    return allowed and not locker.paced(conn)


@views.get("/status")
def status():
    def query(conn):
        return {"due": _governor_due(conn, time.time()),
                "last_fetch_utc": conn.execute("SELECT MAX(fetched_at_utc) FROM quote").fetchone()[0],
                # Every sport's prices, so a screen left open can redraw itself.
                "last_price_utc": conn.execute("SELECT MAX(fetched_at_utc) FROM quote_history").fetchone()[0]}
    return jsonify(fetching=scheduler.fetching(), **_read(query))


def _attach(conn, found, now):
    """Price lines, pull notices and history picks for many cards in a fixed number of queries.
    One query per card costs a round trip each to the database."""
    lines = {}
    for market_id, runner, price in conn.execute(
            "SELECT h.market_id, h.runner, h.price FROM quote_history h JOIN market m ON m.market_id = h.market_id "
            "WHERE m.event_start_utc > ? ORDER BY h.fetched_at_utc", (now,)).fetchall():
        lines.setdefault((market_id, runner), []).append(price)
    picks = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT market_id, runner, chance FROM history_pick").fetchall()}
    scratched = {}
    for market_id, runner, at in conn.execute(
            "SELECT market_id, runner, detected_at_utc FROM scratching").fetchall():
        scratched.setdefault((market_id, runner), []).append(at)
    out_plain = {(market_id, history.plain(runner)) for market_id, runner in scratched}
    vetoes = {}
    for market_id, runner, at, reason in conn.execute(
            "SELECT market_id, runner, at_utc, reason FROM agent_veto").fetchall():
        vetoes.setdefault((market_id, runner), []).append((at, reason))
    for row in found:  # price lines only for races still to run
        ahead = (row["event_start_utc"] or "") > now
        row["points"] = lines.get((row["market_id"], row["selection"]), []) if ahead else []
        _gate_line(row)
        row["pulled"] = None  # the same rule as last_call.pulled
        since, start, key = row.get("lock_time_utc"), row.get("event_start_utc"), (row["market_id"], row["selection"])
        if since and start:
            if any(since < at < start for at in scratched.get(key, [])):
                row["pulled"] = "Scratched after it locked."
            else:
                row["pulled"] = next((why for at, why in vetoes.get(key, []) if since < at < start), None)
        pick = picks.get(row["market_id"])
        row["history_pick"] = pick and {"runner": pick[0], "chance": pick[1],
                                        "scratched": (row["market_id"], history.plain(pick[0])) in out_plain}


@views.get("/cards")
def cards():
    def query(conn):
        upcoming = conn.execute(
            "SELECT MIN(event_start_utc) FROM market WHERE event_start_utc > ?",
            (engine.now_utc(),)).fetchone()[0]
        found = _rows(conn, CARD_SQL + OPEN + " AND t.market_type <> 'FUTURES' AND (t.chain_seq IS NOT NULL OR ("
                      "(m.sport IN ('TB','HRN','GRY')) AND (m.event_start_utc IS NULL OR m.event_start_utc > ?)))"
                      " ORDER BY COALESCE(t.event_start_utc, m.event_start_utc)", (engine.now_utc(),))
        _attach(conn, found, engine.now_utc())
        return {"cards": found,
                "next_meeting_utc": upcoming}
    return jsonify(_read(query))


@views.get("/cards/<ticket_id>")
def card(ticket_id):
    def query(conn):
        rows = _rows(conn, CARD_SQL + " WHERE t.ticket_id = ?", (ticket_id,))
        if not rows:
            return None, []
        lines = price_lines(conn, rows[0]["market_id"])
        rows[0]["points"] = lines.get(rows[0]["selection"], [])
        _gate_line(rows[0])
        rows[0]["pulled"] = last_call.pulled(conn, rows[0])
        rows[0]["history_pick"] = form_model.saved(conn, rows[0]["market_id"])
        rows[0]["history"] = {history.plain(name): held for name, held in
                              history.features(conn, rows[0]["market_id"]).items()}.get(history.plain(rows[0]["selection"]))
        rows[0]["notes"] = [r[0] for r in conn.execute(
            "SELECT note FROM card_note WHERE market_id = ? ORDER BY at_utc", (rows[0]["market_id"],)).fetchall()]
        return rows[0], [{"name": name, "points": points}
                         for name, points in sorted(lines.items(), key=lambda kv: kv[1][-1])]
    found, runners = _read(query)
    if not found:
        return jsonify(error="no such card"), 404
    # fused_probability is null for a FAVOURITE; reads are not stored.
    return jsonify(card=found, runners=runners, agent_reads=None, fused_probability=found["confidence"],
                   gates=None, closing_price=found["closing_price"])


def blockers(rows, state, chain, now):
    """What stands between the trial and sign-off."""
    races = rows
    waiting = sum(1 for r in races if r["confirm_status"] == "UNCONFIRMED" and r["outcome"] != "UNSETTLED")
    unsettled = sum(1 for r in races if r["outcome"] == "UNSETTLED")
    missing = sum(1 for r in races if not r["outcome"] and r["event_start_utc"] and r["event_start_utc"] <= now)
    own = sum(1 for r in races if r["confirm_status"] == "SELF-CONFIRMED")
    found = []
    if state == "PENDING":
        found.append("No confirmed result yet, so the trial is still PENDING.")
    if waiting:
        found.append(f"Results UNCONFIRMED, needing a second member: {waiting}.")
    if own:
        found.append(f"Results only SELF-CONFIRMED: {own}. A second member can still confirm them.")
    if unsettled:
        found.append(f"Results marked UNSETTLED: {unsettled}.")
    if missing:
        found.append(f"Locked cards run with no result entered: {missing}.")
    if chain["status"] == "BROKEN":
        found.append("The hash chain is BROKEN.")
    return found


@views.get("/ledger")
def ledger():
    def query(conn):
        rows = _rows(conn, """SELECT r.result_id, t.ticket_id, t.market_id, t.selection, t.operator_id,
            t.price_taken, t.closing_price, t.lock_time_utc, t.stake, r.outcome, r.confirm_status, r.entered_at_utc, r.entered_by, r.void_reason, t.market_type, m.sport,
            (SELECT a.official_domain FROM settlement_authority a
             WHERE a.sport = m.sport AND a.market_type = t.market_type) AS authority,
            (SELECT 1 FROM self_confirm s WHERE s.result_id = r.result_id) AS self_confirmed,
            (SELECT 1 FROM clv_sample c WHERE c.ticket_id = t.ticket_id) AS clv_sampled,
            m.venue, m.race_no, m.market_name,
            COALESCE(t.event_start_utc, m.event_start_utc) AS event_start_utc
            FROM trial_ticket t JOIN display_market m ON m.market_id = t.market_id
            LEFT JOIN trial_result r ON r.ticket_id = t.ticket_id AND r.superseded_by IS NULL
            WHERE t.chain_seq IS NOT NULL OR r.result_id IS NOT NULL
            ORDER BY COALESCE(t.event_start_utc, m.event_start_utc) DESC""")
        for row in rows:  # racing: the meeting's own state
            domains = racing_authorities.domains_for(conn, row.pop("market_id"), row["sport"])
            if domains:
                row["authority"] = domains[0]
        for row in rows:
            if row.pop("self_confirmed") and row["confirm_status"] == "UNCONFIRMED":
                row["confirm_status"] = "SELF-CONFIRMED"
        for row in rows:  # CLV as a percent: locked / closing - 1
            row["clv"] = (round((row["price_taken"] / row["closing_price"] - 1) * 100, 1)
                          if row["price_taken"] and row["closing_price"] else None)
        state, unconfirmed = conn.execute(
            "SELECT state, unconfirmed_count FROM trial WHERE trial_id = 1").fetchone()
        chain = verify_chain(conn)
        return {"rows": rows, "trial_state": state, "unconfirmed_count": unconfirmed,
                "chain": chain, "blockers": blockers(rows, state, chain, engine.now_utc())}
    return jsonify(_read(query))


def _secret_text(variable):
    """Read a file kept out of this public repo, such as a Render secret file."""
    try:
        return Path(os.environ[variable]).read_text(encoding="utf-8")
    except (KeyError, OSError, UnicodeDecodeError):
        return None


@views.get("/self-test")
def self_test():
    playbook = _secret_text("PLAYBOOK_PATH")
    return jsonify(
        constitution=_secret_text("CONSTITUTION_PATH"),
        playbook_hash=hashlib.sha256(playbook.encode()).hexdigest() if playbook else None,
        chain=_read(verify_chain),
        gates=[name for name, _ in hard_gates.GATES],
        extra_checks=list(hard_gates.EXTRA_CHECKS),
        calibration_exists=hard_gates.CALIBRATION_EXISTS,
        stub_mode=hard_gates.stub_allowed(),
        database=db.backend(),
        gate={"status": "NOT RECORDED",
              "note": "gate.py runs outside the server; no result is stored here"})


@views.get("/operators")
def operators():
    rows = _read(lambda c: _rows(
        c, "SELECT operator_id, health, supports_multis, deep_link_template, terms_url, "
           "verified_by, verified_at, health_checked_at FROM operator_registry ORDER BY operator_id"))
    for r in rows:
        extra = BY_ID.get(r["operator_id"], {})
        r["sports"], r["note"] = extra.get("sports", []), extra.get("note", "")
        r["routable"] = r["health"] == "OK"
        if not r["routable"]:
            r["deep_link_template"] = None
    return jsonify(operators=rows)


@views.get("/version")
def version():
    return jsonify(commit=os.getenv("RENDER_GIT_COMMIT", "local")[:7], mode="read-only shell")


@views.get("/probe")
def probe_betfair():
    """Token-authed (app.before_request). Off unless PROBE_ENABLED=1."""
    if os.getenv("PROBE_ENABLED") != "1":
        return jsonify(error="not found"), 404
    return jsonify(results={name: probe.check(req) for name, req in probe.all_requests().items()},
                   relay_env=probe.relay_env())
