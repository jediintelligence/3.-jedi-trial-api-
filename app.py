import hmac
import math
import os
import sqlite3
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Flask, g, jsonify, request

import auth
import db
import engine
import scheduler
from backend import intel, racing_authorities, ready
from backend.api import agents
from backend.product import product
from views import PUBLIC_PATHS, views

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024

db.init_db()
app.register_blueprint(views)
app.register_blueprint(agents)
app.register_blueprint(product)
scheduler.start()

TOKEN_LIFETIME = timedelta(hours=24)
CLOCK_SKEW = timedelta(minutes=5)
RATE_LIMIT, RATE_WINDOW = 60, 60.0
MEMBER_RATE_LIMIT = 300  # one screen asks several things and checks every 15 seconds

# Per token name, in memory: only correct with a single worker process.
_hits = defaultdict(deque)
_lock = threading.Lock()


def _bearer():
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    return token if scheme.lower() == "bearer" else ""


def _is_service(token):
    expected = os.getenv("SERVICE_TOKEN", "")
    return len(expected) >= 32 and hmac.compare_digest(token.encode(), expected.encode())


def _pair_name(token):
    """Which of the two expiring tokens was supplied, if it is still valid."""
    for name in ("TEST_TOKEN_1", "TEST_TOKEN_2"):
        expected, _, issued = os.getenv(name, "").partition(":")
        if not expected or not hmac.compare_digest(token.encode(), expected.encode()):
            continue
        try:
            issued_at = datetime.fromisoformat(issued.replace("Z", "+00:00"))
        except ValueError:
            return None
        if issued_at.tzinfo is None:
            return None
        age = datetime.now(timezone.utc) - issued_at
        return name if -CLOCK_SKEW <= age <= TOKEN_LIFETIME else None
    return None


def _rate_limited(name, limit=RATE_LIMIT):
    now = time.monotonic()
    with _lock:
        hits = _hits[name]
        while hits and now - hits[0] >= RATE_WINDOW:
            hits.popleft()
        if len(hits) >= limit:
            return True
        hits.append(now)
        return False


def _caller():
    """(name, member or None, may write). The expiring pair works only until a member exists."""
    token = _bearer()
    if not token:
        return None, None, False
    if _is_service(token):
        # gate.py's own identity: it may only send an empty /settle, which writes nothing.
        empty = request.path == "/settle" and not request.get_json(silent=True)
        return "SERVICE", None, empty
    conn = db.connect()
    try:
        member = auth.find(conn, token)
        if member:
            return member["member_id"], member, member["can_settle"]
        if auth.any_member(conn):
            return None, None, False
    finally:
        conn.close()
    name = _pair_name(token)
    return name, None, name is not None


@app.before_request
def require_token():
    if request.path in PUBLIC_PATHS or request.path == "/join":
        return None
    name, member, may_write = _caller()
    if name is None:
        return jsonify(error="unauthorised"), 401
    if _rate_limited(name, MEMBER_RATE_LIMIT if member else RATE_LIMIT):
        return jsonify(error="rate limit exceeded"), 429
    if request.method == "POST" and not may_write and request.path != "/paper/results":  # reads only
        return jsonify(error="this member is not approved to record results"), 403
    g.token_name, g.member, g.may_write = name, member, may_write


@app.post("/join")
def join():
    """Public: the app signs itself in. A new member is read-only until approved."""
    data = request.get_json(silent=True)
    device = data.get("device") if isinstance(data, dict) else None
    conn = db.connect()
    try:
        member = auth.find(conn, _bearer()) if _bearer() else None
        if member:  # already signed in: only note which phone this is
            auth.bind(conn, member["member_id"], device)
            return jsonify(member_id=member["member_id"])
        if _rate_limited("join"):
            return jsonify(error="rate limit exceeded"), 429
        return jsonify(auth.join(conn, device))
    except ValueError as exc:
        return jsonify(error=str(exc)), 403
    finally:
        conn.close()


@app.get("/me")
def me():
    member = g.member or {}
    second = None
    if member:
        conn = db.connect()
        try:
            second = auth.second_member_exists(conn, member["member_id"])
        finally:
            conn.close()
    return jsonify(second_member=second, owner=member.get("owner", False), member_id=member.get("member_id"), expires_at_utc=member.get("expires_at_utc"),
                   can_settle=g.may_write)


@app.after_request
def security_headers(response):
    if request.method != "GET" and response.status_code < 400 and request.path not in ("/join", "/paper/results"):  # these two change no screen
        ready.expire()
    response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


@app.post("/fetch-now")
def fetch_now():
    """Token-authed (require_token). The governor can still refuse."""
    return jsonify(scheduler.fetch_now())


@app.get("/health")
def health():
    return jsonify(status="ok")


MARKET_TYPES = ("MATCH", "FUTURES", "LINE", "SPECIAL")
OUTCOMES = ("WIN", "LOSS", "VOID", "UNSETTLED")


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _fields(data, required, optional=()):
    _require(isinstance(data, dict), "JSON object required")
    unknown = sorted(set(data) - set(required) - set(optional))
    _require(not unknown, f"fields not accepted: {unknown}")
    missing = [k for k in required if data.get(k) in (None, "")]
    _require(not missing, f"missing fields: {missing}")
    return data


def _text(data, *keys):
    for key in keys:
        value = data.get(key)
        _require(value is None or (isinstance(value, str) and value), f"{key} must be text")


def _number(value, name):
    ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    _require(ok and math.isfinite(value), f"{name} must be a number")
    return float(value)


def _utc(data, key):
    # The engine compares these as strings, so only one format is safe.
    if data.get(key) is not None:
        try:
            datetime.strptime(data[key], "%Y-%m-%dT%H:%M:%SZ")
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be YYYY-MM-DDTHH:MM:SSZ") from None


def route(path):
    """POST route that runs with its own connection and maps bad input to 400."""
    def wrap(handler):
        @wraps(handler)
        def view():
            conn = db.connect()
            try:
                return jsonify(handler(conn, request.get_json(silent=True)))
            except (ValueError, sqlite3.IntegrityError) as exc:
                return jsonify(error=str(exc)), 400
            finally:
                conn.close()
        app.post(path)(view)
        return handler
    return wrap


@route("/market")
def create_market(conn, data):
    d = _fields(data, ("market_id", "sport", "market_type"),
                ("event_start_utc", "scheduled_conclusion_utc", "state"))
    _text(d, "market_id", "sport", "market_type")
    _require("state" not in d or d["state"] in racing_authorities.DOMAINS, "unknown state")
    _require(d["market_type"] in MARKET_TYPES, "invalid market_type")
    _utc(d, "event_start_utc")
    _utc(d, "scheduled_conclusion_utc")
    with conn:
        conn.execute(
            "INSERT INTO market (market_id, sport, market_type, event_start_utc, "
            "scheduled_conclusion_utc) VALUES (?,?,?,?,?)",
            (d["market_id"], d["sport"], d["market_type"],
             d.get("event_start_utc"), d.get("scheduled_conclusion_utc")),
        )
        if "state" in d:
            conn.execute("INSERT OR IGNORE INTO market_state (market_id, state) VALUES (?,?)",
                         (d["market_id"], d["state"]))
    return {"market_id": d["market_id"]}


def _market_type(conn, market_id):
    row = conn.execute("SELECT market_type FROM market WHERE market_id = ?", (market_id,)).fetchone()
    _require(row, f"Missing market {market_id}")
    return row[0]


@route("/ticket")
def create_ticket(conn, data):
    d = _fields(data, ("ticket_id", "market_id", "operator_id", "selection", "stake"), ("legs",))
    _text(d, "ticket_id", "market_id", "operator_id", "selection")
    stake = _number(d["stake"], "stake")
    legs = d.get("legs") or []
    _require(isinstance(legs, list), "legs must be a list")
    with conn:
        conn.execute(
            "INSERT INTO trial_ticket (ticket_id, market_id, market_type, operator_id, "
            "selection, stake) VALUES (?,?,?,?,?,?)",
            (d["ticket_id"], d["market_id"], _market_type(conn, d["market_id"]),
             d["operator_id"], d["selection"], stake),
        )
        for leg in legs:
            _fields(leg, ("ticket_leg_id", "market_id", "selection", "odds"))
            _text(leg, "ticket_leg_id", "market_id", "selection")
            conn.execute(
                "INSERT INTO ticket_leg (ticket_leg_id, ticket_id, market_id, market_type, "
                "selection, odds) VALUES (?,?,?,?,?,?)",
                (leg["ticket_leg_id"], d["ticket_id"], leg["market_id"],
                 _market_type(conn, leg["market_id"]), leg["selection"],
                 _number(leg["odds"], "odds")),
            )
    return {"ticket_id": d["ticket_id"], "legs": len(legs)}


@route("/lock")
def lock(conn, data):
    if intel.paused():
        raise ValueError(intel.PAUSED_WHY)
    d = _fields(data, ("ticket_id", "price_taken"))
    _text(d, "ticket_id")
    vetoed = conn.execute(
        "SELECT v.reason FROM trial_ticket t JOIN agent_veto v ON v.market_id = t.market_id "
        "AND v.runner = t.selection AND v.agent = 'SKEPTIC' WHERE t.ticket_id = ?", (d["ticket_id"],)).fetchone()
    if vetoed:
        conn.commit()
        raise ValueError(vetoed[0])
    held = conn.execute("SELECT market_id FROM trial_ticket WHERE ticket_id = ?", (d["ticket_id"],)).fetchone()
    body = not held or racing_authorities.lockable(conn, held[0])
    conn.commit()
    _require(body, racing_authorities.NO_BODY)
    return engine.lock_ticket(conn, d["ticket_id"], _number(d["price_taken"], "price_taken"))


# entered_by and confirmed_by always come from the token, never from the body.
@route("/settle")
def settle(conn, data):
    d = _fields(data, ("result_id", "ticket_id", "outcome", "official_source_url"),
                ("void_reason", "supersedes"))
    _text(d, *d)
    has_legs = conn.execute("SELECT 1 FROM ticket_leg WHERE ticket_id = ?", (d["ticket_id"],)).fetchone()
    _require(not has_legs, "ticket has legs: use /settle-multi")
    racing_authorities.check(conn, d["ticket_id"], d["official_source_url"])
    conn.commit()
    return engine.settle_ticket(conn, entered_by=g.token_name, **d)


@route("/settle-multi")
def settle_multi(conn, data):
    d = _fields(data, ("result_id", "ticket_id", "leg_outcomes", "official_source_url"),
                ("supersedes",))
    _text(d, "result_id", "ticket_id", "official_source_url", "supersedes")
    _require(isinstance(d["leg_outcomes"], list), "leg_outcomes must be a list")
    for leg in d["leg_outcomes"]:
        _fields(leg, ("ticket_leg_id", "outcome"), ("void_reason", "official_source_url"))
        _text(leg, *leg)
        _require(leg["outcome"] in OUTCOMES, "invalid leg outcome")
    ids = [leg["ticket_leg_id"] for leg in d["leg_outcomes"]]
    _require(len(ids) == len(set(ids)), "duplicate ticket_leg_id")
    for leg in d["leg_outcomes"]:
        found = conn.execute("SELECT market_id FROM ticket_leg WHERE ticket_leg_id = ?",
                             (leg["ticket_leg_id"],)).fetchone()
        if found:
            racing_authorities.check_market(conn, found[0], leg.get("official_source_url") or d["official_source_url"])
    conn.commit()
    return engine.settle_multi_ticket(conn, entered_by=g.token_name, **d)


@route("/confirm")
def confirm(conn, data):
    d = _fields(data, ("result_id",), ("self_confirm",))
    _text(d, "result_id")
    _require(d.get("self_confirm") in (None, True, False), "self_confirm must be true or false")
    if d.get("self_confirm") is True:  # explicit, never a fallback taken for the caller
        _require(g.member, "self-confirm needs a signed-in member")
        return auth.self_confirm(conn, d["result_id"], g.token_name)
    return engine.confirm_result(conn, d["result_id"], g.token_name)
