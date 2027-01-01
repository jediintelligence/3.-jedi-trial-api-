"""Ready-made copies of the heavy screens. The server has a small share of one processor
and these take seconds to build, so a copy is sent at once and a fresh one made behind it.

Only for answers that are the same for everyone who gets the key. A race that has started
since the copy was made is taken out of it. Any change a person makes drops every copy.
"""
import os
import threading
import time
from datetime import datetime, timezone

import db

FRESH, KEEP, MOST, WANTED = 45, 420, 30, 3600  # seconds before a new copy, seconds it may be sent, copies, seconds since asked for
LISTS = ("singles", "multis", "best", "long")
_held, _asked, _making = {}, {}, set()
_lock, _one, _round = threading.Lock(), threading.Lock(), [0]
_clock = time.monotonic


def expire():
    with _lock:
        _round[0] += 1
        _held.clear()


def _started(row, stamp):
    rows = row.get("legs") or [row]
    return any((r.get("start_utc") or "9") <= stamp for r in rows)


def _coming(value, stamp):
    if isinstance(value, dict):
        return {k: _coming(v, stamp) for k, v in value.items()}
    return [r for r in value if not (isinstance(r, dict) and _started(r, stamp))]


def without_started(found, now=None):
    """The same answer less what has started, or None when its headline pick has."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(found.get("favourite"), dict) and _started(found["favourite"], stamp):
        return None
    return {k: _coming(v, stamp) if k in LISTS and isinstance(v, (dict, list)) else v for k, v in found.items()}


def _make(key, build):
    mark = _round[0]
    value = build()
    with _lock:
        if mark == _round[0]:  # nothing changed while it was being made
            _held[key] = (_clock(), value, build)
            while len(_held) > MOST:
                _held.pop(min(_held, key=lambda k: _held[k][0]))
    return value


def _behind(key, build):
    with _lock:
        if key in _making:
            return
        _making.add(key)

    def work():
        try:
            with _one:  # one at a time: there is little processor to share
                _make(key, build)
        except Exception as exc:
            print(f"[ready] {key[0]} kept its older copy ({type(exc).__name__})", flush=True)
        finally:
            with _lock:
                _making.discard(key)
            db.release()
    threading.Thread(target=work, name="ready", daemon=True).start()


def serve(key, build, keep=KEEP):
    """build() must not read the request: it also runs after the reply has gone."""
    if not os.getenv("RENDER"):  # tests and local runs always build
        return build()
    _asked[key] = _clock()
    held = _held.get(key)
    if held and _clock() - held[0] < keep:
        found = without_started(held[1])
        if found is not None:
            if _clock() - held[0] > FRESH:
                _behind(key, build)
            return found
    return _make(key, build)


def warm(first=()):
    """Called after each round of work: renew what people have looked at in the last hour,
    and make the front page's copies after a restart. Not all day: each one reads the database."""
    if not os.getenv("RENDER"):
        return
    for key, build in first:
        if key not in _held:
            _behind(key, build)
    for key, (made, _, build) in list(_held.items()):
        if _clock() - made > KEEP / 2 and _clock() - _asked.get(key, -WANTED) < WANTED:
            _behind(key, build)
