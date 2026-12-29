"""In-app background loop: the quote fetcher.

The governor in engine.py decides when a fetch is actually due. Start this in
one process only (gunicorn --workers 1).
"""
import os
import sys
import threading
import time

import db
import fetcher
import locker
import monitor
from backend import archive, store, afl, clv, evidence, markets, runner

TICK_SECONDS = 60
_busy = threading.Lock()
_started = threading.Event()


def log(message):
    print(f"[quotes] {message}", flush=True)


class Scheduler:
    def __init__(self):
        self.client, self.stopped, self.last = None, False, None
        self.looked = False
        self.monitor = monitor.Monitor()
        self.governor = None
        self.priced_at = 0.0
        self.swept_at = None

    def tick(self, pace=False):
        """Run at most one fetch, then any lock that is due. Runs are not stacked."""
        if not _busy.acquire(blocking=False):
            return "SKIP:BUSY"
        self.governor = fetcher.last_governor = None
        try:
            kind = self._due() if pace else "manual"
            message = "SKIP:PACED" if kind is None else self._run()
            if message.startswith(("PASS", "RED")) and kind:
                self._log_fetch(kind)
            self.governor = fetcher.last_governor
        except Exception as exc:
            message = f"RED {type(exc).__name__}"  # messages could echo secrets
        finally:
            self._price_due()
            self._sweep()
            self._lock_due()
            self._sample_clv()
            self._record_results()
            self._afl()
            try:
                store.run(archive.capture)
            except Exception as exc:
                log(f"ARCHIVE_FAILED {type(exc).__name__}")
            _busy.release()
        if message != self.last:
            log(message)
            self.last = message
        self._watch(message)
        if os.getenv("RENDER") and "pytest" not in sys.modules:
            runner.after_tick()
        return message

    def _due(self):
        conn = db.connect()
        try:
            if not self.looked:
                self.looked = True
                if not conn.execute("SELECT 1 FROM track LIMIT 1").fetchone():
                    found = db.ceiling()
                    if found:
                        log(f"DB_CEILING {found[0]} connections held at once on top of this one; "
                            f"{'refused after that: ' + found[1] if found[1] else 'test limit reached, none refused'}")
                    return "cycle"
            return locker.due_kind(conn)
        finally:
            conn.close()

    def _log_fetch(self, kind):
        try:
            conn = db.connect()
            try:
                locker.log_fetch(conn, kind)
            finally:
                conn.close()
        except Exception as exc:
            log(f"FETCH_LOG_FAILED {type(exc).__name__}")

    def _price_due(self):
        """Markets close to their start are priced every few minutes. These pulls
        are outside the governor's cycle budget, which covers the catalogue."""
        if not os.getenv("RENDER") or self.stopped or fetcher.missing_env():
            return
        if time.monotonic() - self.priced_at < markets.PRICE_EVERY_MINUTES * 60 - 5:
            return
        self.priced_at = time.monotonic()
        try:
            self.client = self.client or fetcher.Betfair(*(os.environ[n] for n in fetcher.ENV))
            conn = db.connect()
            try:
                fetcher.price(conn, self.client)
            finally:
                conn.close()
        except Exception as exc:  # messages could echo secrets
            self.stopped = "LOGIN_FAILED" in str(exc) if isinstance(exc, fetcher.FetchError) else False
            log(f"PRICE_FAILED {type(exc).__name__}")

    def _sweep(self):
        if not os.getenv("RENDER") or self.stopped or fetcher.missing_env():
            return
        if self.swept_at and time.monotonic() - self.swept_at < markets.SWEEP_EVERY_MINUTES * 60 - 5:
            return
        self.swept_at = time.monotonic()
        try:
            self.client = self.client or fetcher.Betfair(*(os.environ[n] for n in fetcher.ENV))
            conn = db.connect()
            try:
                fetcher.sweep(conn, self.client)
            finally:
                conn.close()
        except Exception as exc:  # messages could echo secrets
            log(f"SWEEP_FAILED {type(exc).__name__}")

    def _sample_clv(self):
        if not os.getenv("RENDER"):
            return
        try:
            conn = db.connect()
            try:
                clv.run(conn)
            finally:
                conn.close()
        except Exception as exc:
            log(f"CLV_FAILED {type(exc).__name__}")

    def _record_results(self):
        if not os.getenv("RENDER") or not self.client:
            return
        try:
            conn = db.connect()
            try:
                evidence.record_results(conn, self.client)
            finally:
                conn.close()
        except Exception as exc:
            log(f"RESULTS_FAILED {type(exc).__name__}")

    def _afl(self):
        if not os.getenv("RENDER") or not afl.contact():
            return
        try:
            conn = db.connect()
            try:
                found = afl.refresh(conn)
                if found:
                    log(f"AFL season {found[0]}: {found[1]} games")
            finally:
                conn.close()
        except Exception as exc:  # the request carries an email address
            log(f"AFL_FAILED {type(exc).__name__} {getattr(exc, 'code', '')}")

    def _lock_due(self):
        try:
            conn = db.connect()
            try:
                locker.run(conn)
            finally:
                conn.close()
        except Exception as exc:  # a failed lock is retried next minute
            log(f"LOCK_FAILED {type(exc).__name__}")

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


# One per process, shared by the loop and /fetch-now, so a refused login stops both.
_scheduler = Scheduler()


def fetching():
    """True while a tick is running in this process."""
    return _busy.locked()


def fetch_now():
    """Ask the governor now. It alone decides; spacing and budget still apply."""
    result = _scheduler.tick()
    return {"governor": _scheduler.governor, "result": result}


def _loop():
    scheduler, pause = _scheduler, threading.Event()
    if os.getenv("ALERT_TEST"):
        scheduler.monitor.test()
    while True:
        scheduler.tick(pace=True)
        pause.wait(TICK_SECONDS)


def start():
    """Only on the running Render service, never under pytest (the build runs it)."""
    if _started.is_set() or not os.getenv("RENDER") or "pytest" in sys.modules:
        return False
    _started.set()
    runner.report_missing()
    threading.Thread(target=_loop, name="quotes", daemon=True).start()
    return True
