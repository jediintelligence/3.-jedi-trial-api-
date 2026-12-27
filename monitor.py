"""Alerts, sent to an ntfy topic and by email. Reads the database, never writes it.

NTFY_TOPIC    the topic to publish to (anyone who knows it can read it)
NTFY_TOKEN    an ntfy account token, if the server is refused without one
RESEND_API_KEY  email goes through Resend's HTTPS API: Render's free plan blocks SMTP
ALERT_EMAIL   who gets the email
ALERT_TEST    set to anything to send one test alert when the service starts
"""
import json
import os
import time
import urllib.request
from datetime import datetime, timezone

EMAIL_TO = "Ironroseentertainment@outlook.com"
OVERDUE_HOURS = 3   # a locked ticket with no result this long after the start
PENDING_HOURS = 24  # the trial still PENDING this long after its first lock
REPEAT_SECONDS = 6 * 3600  # an unchanged condition is not re-sent sooner
RETRY_SECONDS = 30 * 60    # after both channels failed; no hammering a refusal


def _post(url, data, headers):
    headers = {"User-Agent": "BetTruth/0.1", **headers}
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=10) as reply:
        return reply.status


def send_ntfy(title, body, priority, post=_post):
    topic = os.getenv("NTFY_TOPIC")
    if not topic:
        return "not configured"
    headers, token = {"Title": title, "Priority": priority}, os.getenv("NTFY_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return _outcome(lambda: post(f"https://ntfy.sh/{topic}", body.encode(), headers))


def send_email(title, body, post=_post):
    key = os.getenv("RESEND_API_KEY")
    if not key:
        return "not configured"
    payload = {"from": "Bet Truth <onboarding@resend.dev>", "subject": title, "text": body,
               "to": [os.getenv("ALERT_EMAIL") or EMAIL_TO]}
    return _outcome(lambda: post("https://api.resend.com/emails", json.dumps(payload).encode(),
                                 {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}))


def _outcome(call):
    try:
        return f"sent {call()}"
    except Exception as exc:  # the message could echo the key or topic
        return f"FAILED {type(exc).__name__} {getattr(exc, 'code', '')}".strip()


def _hours_since(stamp, now):
    then = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    return (now - then).total_seconds() / 3600


def check(conn, message, now):
    """[(key, value, priority, title, body)] for every condition that holds."""
    alerts = []

    def add(key, value, title, body, priority="high"):
        alerts.append((key, value, priority, title, body))

    if "HTTP_402" in message:
        add("402", 1, "CRITICAL: HTTP 402", "The data source refused for payment (402). Cycle missed.",
            "urgent")
    missed = conn.execute("SELECT cycle_missed_count FROM quote_governor WHERE id = 1").fetchone()[0]
    if missed:
        add("missed", missed, "Cycle MISSED", f"{missed} fetch cycle(s) missed.")
    unconfirmed = conn.execute("SELECT unconfirmed_count FROM trial WHERE trial_id = 1").fetchone()[0]
    if unconfirmed:
        add("unconfirmed", unconfirmed, "Unconfirmed results",
            f"{unconfirmed} result(s) waiting for confirmation.")
    waiting = conn.execute(
        "SELECT t.ticket_id, COALESCE(t.event_start_utc, m.event_start_utc) FROM trial_ticket t "
        "JOIN market m ON m.market_id = t.market_id WHERE t.chain_seq IS NOT NULL AND NOT EXISTS "
        "(SELECT 1 FROM trial_result r WHERE r.ticket_id = t.ticket_id AND r.superseded_by IS NULL)"
    ).fetchall()
    late = sorted(t for t, start in waiting if _hours_since(start, now) > OVERDUE_HOURS)
    if late:
        add("overdue", ",".join(late), "Settlement overdue",
            f"{len(late)} locked ticket(s) unsettled {OVERDUE_HOURS}h after the start: {', '.join(late[:5])}")
    state = conn.execute("SELECT state FROM trial WHERE trial_id = 1").fetchone()[0]
    first = conn.execute("SELECT MIN(lock_time_utc) FROM trial_ticket WHERE chain_seq IS NOT NULL").fetchone()[0]
    if state == "PENDING" and first and _hours_since(first, now) > PENDING_HOURS:
        add("pending", first, "Trial still PENDING",
            f"PENDING for over {PENDING_HOURS}h since the first lock ({first}).")
    return alerts


class Monitor:
    def __init__(self, post=_post):
        self.post, self.sent = post, {}  # key: (value, not before). Lost on restart.

    def emit(self, key, priority, title, body):
        ntfy = send_ntfy(title, body, priority, self.post)
        email = send_email(f"Bet Truth: {title}", body, self.post)
        print(f"[alert] {key}: ntfy {ntfy}; email {email}", flush=True)
        return ntfy, email

    def run(self, conn, message, now=None, clock=time.time):
        for key, value, priority, title, body in check(conn, message, now or datetime.now(timezone.utc)):
            previous = self.sent.get(key)
            if previous and previous[0] == value and clock() < previous[1]:
                continue
            delivered = any(r.startswith("sent") for r in self.emit(key, priority, title, body))
            self.sent[key] = (value, clock() + (REPEAT_SECONDS if delivered else RETRY_SECONDS))

    def test(self):
        return self.emit("test", "default", "Test alert",
                         "Test from the live server. Alerts are wired. Nothing is wrong.")
