"""Ask Straya plug-ins: the place to add anything useful to the engine.

How to add one: put a new .py file in this folder with
    NAME = "short_id"
    TITLE = "What shoppers see it as"
    DESCRIPTION = "One line on what it adds"
    def run(question, terms): return {...} or None
It is picked up on the next deploy, switched on by default, and free for
shoppers. To switch one off without deleting it, add its NAME to the
PLUGINS_OFF environment variable on Render (names separated by commas).
A plug-in that errors or is slow is skipped, so it can never break search.
"""
import importlib
import os
import pkgutil
import threading

_loaded = []


def _off():
    return {p.strip() for p in os.environ.get("PLUGINS_OFF", "").split(",") if p.strip()}


def load():
    if _loaded:
        return _loaded
    for info in pkgutil.iter_modules(__path__):
        mod = importlib.import_module(__name__ + "." + info.name)
        if hasattr(mod, "NAME") and callable(getattr(mod, "run", None)):
            _loaded.append(mod)
    _loaded.sort(key=lambda m: m.NAME)
    return _loaded


def listing():
    off = _off()
    return [{"name": m.NAME, "title": m.TITLE, "description": m.DESCRIPTION,
             "on": m.NAME not in off} for m in load()]


def run_all(question, terms, budget=2.5):
    """Run every switched-on plug-in in parallel; keep what finishes in time."""
    off = _off()
    out = {}
    threads = []

    def one(mod):
        try:
            res = mod.run(question, terms)
            if res:
                out[mod.NAME] = res
        except Exception:  # a broken plug-in is skipped, never fatal
            pass

    for mod in load():
        if mod.NAME in off:
            continue
        t = threading.Thread(target=one, args=(mod,), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join(budget)
    return dict(out)
