"""A bounded pool of eight, with a limit per item and one deadline over the lot."""
import threading
import time

import db

SIZE = 8


def run(work, items, deadline=None, per_item=None):
    """[(done, result or exception)] in the order given. work(item, abandoned) gets an
    event that is set when its answer is no longer wanted. A late item drops alone."""
    items = list(items)
    results = [(False, None)] * len(items)
    started, gone = {}, [threading.Event() for _ in items]
    finished = [threading.Event() for _ in items]
    lock, queue = threading.Lock(), iter(range(len(items)))
    end = time.monotonic() + deadline if deadline is not None else None

    def worker():
        try:
            while True:
                with lock:
                    n = next(queue, None)
                if n is None:
                    return
                if gone[n].is_set() or (end is not None and time.monotonic() >= end):
                    finished[n].set()
                    continue
                started[n] = time.monotonic()
                try:
                    value = (True, work(items[n], gone[n]))
                except Exception as exc:
                    value = (False, exc)
                if not gone[n].is_set():
                    results[n] = value
                finished[n].set()
        finally:
            db.release()

    for _ in range(min(SIZE, len(items))):
        threading.Thread(target=worker, daemon=True).start()
    while not all(f.is_set() or g.is_set() for f, g in zip(finished, gone)):
        now = time.monotonic()
        for n, began in list(started.items()):
            if per_item is not None and not finished[n].is_set() and now - began > per_item:
                results[n] = (False, TimeoutError())
                gone[n].set()
        if end is not None and now >= end:
            for n in range(len(items)):
                if not finished[n].is_set():
                    results[n] = (False, TimeoutError())
                    gone[n].set()
        time.sleep(0.005)
    return results


def fetch(work, items):
    """The same pool for feed requests: any failure is raised, as it would be one by one."""
    out = []
    for done, value in run(lambda item, _: work(item), items):
        if not done:
            raise value
        out.append(value)
    return out
