"""In-app background loop: one boot probe, then the quote fetcher.

The governor in engine.py decides when a fetch is actually due. Start this in
one process only (gunicorn --workers 1).
"""
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.request

import db
import fetcher

TICK_SECONDS = 60
_busy = threading.Lock()
_started = threading.Event()


def log(message):
    print(f"[quotes] {message}", flush=True)


def _requests():
    """Reachability checks only: a placeholder app key and junk credentials."""
    head = {"Accept": "application/json", "X-Application": "probe-placeholder"}
    return {
        "login": urllib.request.Request(
            fetcher.LOGIN_URL, method="POST", headers=head,
            data=b"username=probe-not-a-user&password=not-a-password"),
        "listEventTypes": urllib.request.Request(
            fetcher.API + "listEventTypes/", method="GET", headers=head),
    }


def probe(req, opener=urllib.request.urlopen):
    """JSON with an answer in it is REACHABLE; a web page or no reply is BLOCKED."""
    try:
        with opener(req, timeout=30) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as exc:
        status, body = exc.code, exc.read()
    except Exception as exc:
        return f"BLOCKED status=TRANSPORT body=NONE ({type(exc).__name__})"
    try:
        answer = json.loads(body)
    except ValueError:
        text = body[:4000].decode("utf-8", "replace")
        kind = "HTML" if "<html" in text.lower() else "OTHER"
        title = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
        words = " ".join((title.group(1) if title else text).split())[:80]
        cloudflare = " cloudflare" if "cloudflare" in text.lower() else ""
        return f"BLOCKED status={status} body={kind}{cloudflare} says={words!r}"
    found = json.dumps(answer)
    codes = re.findall(r'"(?:error|errorCode|faultstring)": "([A-Za-z0-9_-]+)"', found)
    return f"REACHABLE status={status} body=JSON error={','.join(codes) or 'none'}"


class Scheduler:
    def __init__(self):
        self.client, self.stopped, self.last = None, False, None

    def tick(self):
        """Run at most one fetch. A run still in progress is not stacked."""
        if not _busy.acquire(blocking=False):
            return "SKIP:BUSY"
        try:
            message = self._run()
        except Exception as exc:
            message = f"RED {type(exc).__name__}"  # messages could echo secrets
        finally:
            _busy.release()
        if message != self.last:
            log(message)
            self.last = message
        return message

    def _run(self):
        if self.stopped:
            return "RED login failed; fetching stopped until restart"
        missing = [n for n in fetcher.ENV if not os.getenv(n)]
        if missing:
            return f"RED missing env: {', '.join(missing)}"
        self.client = self.client or fetcher.Betfair(*(os.environ[n] for n in fetcher.ENV))
        conn = db.connect()
        try:
            ok, message = fetcher.run(conn, self.client)
        finally:
            conn.close()
        # Repeating a refused password every 30 minutes could lock the account.
        self.stopped = "LOGIN_FAILED" in message
        return f"{'PASS' if ok else 'RED'} {message}" if not message.startswith("SKIP") else message


def _loop():
    for name, req in _requests().items():
        log(f"probe {name}: {probe(req)}")
    scheduler, pause = Scheduler(), threading.Event()
    while True:
        scheduler.tick()
        pause.wait(TICK_SECONDS)


def start():
    """Only on the running Render service, never under pytest (the build runs it)."""
    if _started.is_set() or not os.getenv("RENDER") or "pytest" in sys.modules:
        return False
    _started.set()
    threading.Thread(target=_loop, name="quotes", daemon=True).start()
    return True
