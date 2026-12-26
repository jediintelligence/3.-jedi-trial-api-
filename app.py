import hmac
import os
import sqlite3
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from flask import Flask, g, jsonify, request

import db
from engine import settle_ticket

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024

db.init_db()

TOKEN_LIFETIME = timedelta(hours=24)
CLOCK_SKEW = timedelta(minutes=5)
RATE_LIMIT, RATE_WINDOW = 60, 60.0

# Per token name, in memory: only correct with a single worker process.
_hits = defaultdict(deque)
_lock = threading.Lock()


def _token_name():
    """Return which configured token was supplied, if it is still valid."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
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


def _rate_limited(name):
    now = time.monotonic()
    with _lock:
        hits = _hits[name]
        while hits and now - hits[0] >= RATE_WINDOW:
            hits.popleft()
        if len(hits) >= RATE_LIMIT:
            return True
        hits.append(now)
        return False


@app.before_request
def require_token():
    if request.path == "/health":
        return None
    name = _token_name()
    if name is None:
        return jsonify(error="unauthorised"), 401
    if _rate_limited(name):
        return jsonify(error="rate limit exceeded"), 429
    g.token_name = name


@app.after_request
def security_headers(response):
    response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


@app.get("/health")
def health():
    return jsonify(status="ok")


REQUIRED = ("result_id", "ticket_id", "outcome", "official_source_url")
OPTIONAL = ("void_reason", "supersedes")


@app.post("/settle")
def settle():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="JSON object required"), 400
    # entered_by comes from the token. confirmed_by is refused: one caller
    # must not be able to claim the second person's confirmation.
    unknown = sorted(set(payload) - set(REQUIRED) - set(OPTIONAL))
    if unknown:
        return jsonify(error="fields not accepted", fields=unknown), 400
    bad = [k for k in REQUIRED if not isinstance(payload.get(k), str) or not payload[k]]
    bad += [k for k in OPTIONAL if not isinstance(payload.get(k), (str, type(None)))]
    if bad:
        return jsonify(error="missing or invalid fields", fields=bad), 400

    conn = db.connect()
    try:
        result = settle_ticket(conn, entered_by=g.token_name, **payload)
    except (ValueError, sqlite3.IntegrityError) as exc:
        return jsonify(error=str(exc)), 400
    finally:
        conn.close()
    return jsonify(result)
