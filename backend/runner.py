"""Run the agents after a fetch, off the fetch loop. Nothing here may raise into it."""
import threading

from backend import coach, dispatch, providers, upgrade

_busy = threading.Lock()


def report_missing():
    for provider in providers.FREE:
        if providers.missing(provider):
            print(f"[agents] {provider}: missing {', '.join(providers.missing(provider))}", flush=True)


def work(fetched):
    """fetched: a price fetch has just succeeded."""
    if not _busy.acquire(blocking=False):
        return
    try:
        if fetched:
            dispatch.run_cycle()
        coach.daily()
        coach.weekly()
        upgrade.score()
    except Exception as exc:  # the message could echo a secret
        print(f"[agents] FAILED {type(exc).__name__}", flush=True)
    finally:
        _busy.release()


def after_tick(message):
    threading.Thread(target=work, args=(message.startswith("PASS"),), name="agents", daemon=True).start()
