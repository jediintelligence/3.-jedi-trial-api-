"""In-app background loop: the quote fetcher.

The governor in engine.py decides when a fetch is actually due. Start this in
one process only (gunicorn --workers 1).
"""
import os
import sys
import threading

import db
import fetcher
import monitor

TICK_SECONDS = 60
_busy = threading.Lock()
_started = threading.Event()


def log(message):
    print(f"[quotes] {message}", flush=True)


class Scheduler:
    def __init__(self):
        self.client, self.stopped, self.last = None, False, None
        self.monitor = monitor.Monitor()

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
        self._watch(message)
        return message

    def _watch(self, message):
        try:
            conn = db.connect()
            try:
                self.monitor.run(conn, message)
            finally:
                conn.close()
        except Exception as exc:  # alerting must never stop the fetcher
            log(f"MONITOR_FAILED {type(exc).__name__}")

    def _run(self):
        if self.stopped:
            return "RED login failed; fetching stopped until restart"
        missing = fetcher.missing_env()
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
    scheduler, pause = Scheduler(), threading.Event()
    if os.getenv("ALERT_TEST"):
        scheduler.monitor.test()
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
