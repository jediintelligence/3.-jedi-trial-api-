"""Run the agents after a fetch, off the fetch loop. Nothing here may raise into it."""
import threading

import db

from backend import big5, coach, providers, racing_authorities, ready, store, top20, upgrade

_busy = threading.Lock()


def report_missing():
    for provider in providers.FREE:
        if providers.missing(provider):
            print(f"[agents] {provider}: missing {', '.join(providers.missing(provider))}", flush=True)


def work():
    """Coach and scoring. The agents themselves run inside the fetch."""
    if not _busy.acquire(blocking=False):
        return
    try:
        try:  # first, and on its own: a failed coach must not stop the search, nor the search the coach
            store.run(racing_authorities.place_known)  # a new track is matched without anyone opening the app
            big5.search()
        except Exception as exc:
            print(f"[big5] FAILED {type(exc).__name__}", flush=True)
        coach.daily()
        coach.from_exchange()
        coach.weekly()
        coach.ideas()
        top20.record()
        upgrade.score()
        from backend import api, product  # they import the engine this runs beside
        ready.warm(((("scores",), api.scores_data), (("record",), product.record_data), (("boards", "today", None), product.board_data),
                    (("agents", False), api.overview_data)))
    except Exception as exc:  # the message could echo a secret
        print(f"[agents] FAILED {type(exc).__name__}", flush=True)
    finally:
        db.release()
        _busy.release()


def after_tick():
    threading.Thread(target=work, name="agents", daemon=True).start()
