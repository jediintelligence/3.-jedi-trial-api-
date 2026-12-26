import hmac
import os

from flask import Flask, jsonify, request

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024


def _authorised():
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return False
    supplied = token.encode()
    return any(
        expected and hmac.compare_digest(supplied, expected.encode())
        for expected in (os.getenv("TEST_TOKEN_1"), os.getenv("TEST_TOKEN_2"))
    )


@app.before_request
def require_token():
    if request.path != "/health" and not _authorised():
        return jsonify(error="unauthorised"), 401


@app.after_request
def security_headers(response):
    response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.post("/settle")
def settle():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="JSON object required"), 400
    try:
        from engine import settle_ticket
    except ImportError:
        return jsonify(error="engine not installed"), 503
    # UNVERIFIED: argument shape to be matched to engine.py when it arrives.
    return jsonify(result=settle_ticket(**payload))
