"""The signal layer: what the agents said, fed into the fusion.

The racecard rules stay as the baseline. A model's read replaces the baseline for
that agent when it rates every runner. Anything that fails contributes nothing and
the pick goes ahead without it; nothing here may raise into the fetch.
"""
import json
import math
import threading
import time
from datetime import datetime, timedelta, timezone

import db
import engine

from backend import dispatch, sheets, store

HORIZON = timedelta(hours=2)  # only races near enough to lock are worth a call
MARKET_SECONDS = 15           # a market slower than this is dropped, alone
DEADLINE = 90                 # seconds the agents get per fetch
FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def _logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def _within(seconds, work):
    """work(abandoned) on its own thread; raises TimeoutError past the limit."""
    abandoned, box = threading.Event(), {}

    def go():
        try:
            box["result"] = work(abandoned)
        except Exception as exc:
            box["error"] = exc
        finally:
            db.release()

    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        abandoned.set()
        raise TimeoutError
    if "error" in box:
        raise box["error"]
    return box.get("result")


class Cycle:
    def __init__(self, markets, now):
        self.cycle = now.strftime(FORMAT)
        self.signals, self.used = {}, {}
        self.started = time.monotonic()
        horizon = (now + HORIZON).strftime(FORMAT)
        for m in sorted(markets, key=lambda m: m["event_start_utc"]):
            if m["sport"] not in sheets.SPORTS or not self.cycle < m["event_start_utc"] <= horizon:
                continue
            if not self._time_left():
                print(f"[agents] cycle limit reached; {m['market_id']} dropped", flush=True)
                continue
            try:
                self.signals[m["market_id"]] = _within(MARKET_SECONDS, lambda gone, m=m: dispatch.run_market(
                    m["market_id"], m["sport"], self.cycle, True, gone))
            except TimeoutError:
                print(f"[agents] {m['market_id']} timed out; dropped", flush=True)
            except Exception as exc:  # the message could echo a secret
                print(f"[agents] {m['market_id']} failed ({type(exc).__name__}); no agent input", flush=True)

    def _time_left(self):
        return time.monotonic() - self.started < DEADLINE

    def reader(self, base):
        return Reader(base, self)

    def vetoes(self, market_id):
        """{runner: reason} from the skeptic, on this and earlier cycles."""
        try:
            return store.run(lambda c: {r[0]: r[1] for r in c.execute(
                "SELECT runner, reason FROM agent_veto WHERE market_id = ? AND agent = 'SKEPTIC'",
                (market_id,)).fetchall()})
        except Exception as exc:
            print(f"[agents] veto read failed ({type(exc).__name__})", flush=True)
            return {}

    def skeptic(self, market_id, pick):
        """Ask the skeptic about a pick that passed. True if it vetoed it."""
        try:
            signal = _within(MARKET_SECONDS, lambda gone: dispatch.run_skeptic(
                market_id, self.cycle, self._time_left()))
            if not signal:
                return False
            self._use(market_id, signal)
            if pick not in signal["body"]["veto"]:
                return False
            reason = (f"Skeptic vetoed {pick} (version {signal['version']}, {signal['provider']}): "
                      f"{signal['body']['note'] or 'no reason given'}")
            store.run(lambda c: c.execute(
                "INSERT INTO agent_veto (market_id, runner, agent, version, provider, call_id, reason, at_utc) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (market_id, runner, agent) DO NOTHING",
                (market_id, pick, "SKEPTIC", signal["version"], signal["provider"], signal["call_id"], reason,
                 engine.now_utc())))
            return True
        except Exception as exc:
            print(f"[agents] skeptic failed ({type(exc).__name__}); no veto", flush=True)
            return False

    def _use(self, market_id, signal):
        self.used.setdefault(market_id, {})[signal["agent"]] = {
            k: signal[k] for k in ("agent", "version", "provider", "call_id")}

    def contributors(self, market_id):
        return json.dumps(sorted(self.used.get(market_id, {}).values(), key=lambda s: s["agent"]))


class Reader:
    def __init__(self, base, cycle):
        self.base, self.cycle = base, cycle

    def read(self, market_id, sport, selection_ids, now):
        reads = self.base.read(market_id, sport, selection_ids, now)
        try:
            return self._add(reads, market_id, selection_ids)
        except Exception as exc:
            print(f"[agents] signals unread ({type(exc).__name__})", flush=True)
            return reads

    def _add(self, reads, market_id, selection_ids):
        signals = self.cycle.signals.get(market_id, {})
        if not signals:
            return reads
        row = store.run(lambda c: c.execute(
            "SELECT runners FROM field_snapshot WHERE market_id = ? ORDER BY at_utc DESC LIMIT 1",
            (market_id,)).fetchone())
        ids = {name: int(i) for i, name in json.loads(row[0]).items()} if row else {}
        probs, vetoed, weights, drift = dict(reads.probs), set(reads.vetoed), {}, {}
        for name, signal in signals.items():
            weights[name] = signal["weight"]
            body = signal["body"]
            out = {ids[r] for r in body["veto"] if r in ids}
            vetoed |= out
            given = {ids[r]: p for r, p in body["probabilities"].items() if r in ids and ids[r] in selection_ids}
            total = sum(given.values())
            used = bool(out)
            for runner, (before, after) in body.get("shares", {}).items():
                if runner in ids and ids[runner] in selection_ids and signal["weight"] > 0:
                    drift[ids[runner]] = signal["weight"] * (_logit(after) - _logit(before))
                    used = True
            if signal["weight"] > 0:
                if signal["provider"] != "rules" and total > 0 and len(given) == len(selection_ids):
                    probs[name] = {i: p / total for i, p in given.items()}
                    used = True
                elif name in probs:  # the baseline already holds this agent's rule
                    used = True
                    if signal["provider"] != "rules":
                        signal = {**signal, "provider": "rules", "call_id": "rules"}
            if used:
                self.cycle._use(market_id, signal)
        return reads._replace(probs=probs, vetoed=vetoed, weights=weights, drift=drift)


def field_changes(conn, payload, markets, now):
    """Keep each open market's field. A name missing since last time is a scratching."""
    books = {b["marketId"]: b for b in payload["books"]}
    catalogue = {m["marketId"]: m for m in payload["catalogue"]}
    stamp, found = now.strftime(FORMAT), 0
    with conn:
        for m in markets:
            book = books.get(m["market_id"])
            if m["event_start_utc"] <= stamp or not book or book.get("status") != "OPEN" or book.get("inplay"):
                continue
            names = {r["selectionId"]: r["runnerName"] for r in catalogue[m["market_id"]].get("runners", [])}
            field = {str(r["selectionId"]): names[r["selectionId"]] for r in book["runners"]
                     if r.get("status") == "ACTIVE" and r["selectionId"] in names}
            last = conn.execute("SELECT at_utc, runners FROM field_snapshot WHERE market_id = ? "
                                "ORDER BY at_utc DESC LIMIT 1", (m["market_id"],)).fetchone()
            before = json.loads(last[1]) if last else {}
            if field and len(field) < len(before):
                for runner in sorted(set(before.values()) - set(field.values())):
                    conn.execute(
                        "INSERT INTO scratching (market_id, runner, detected_at_utc, previous_at_utc, "
                        "count_before, count_after, source) VALUES (?,?,?,?,?,?,?) "
                        "ON CONFLICT (market_id, runner) DO NOTHING",
                        (m["market_id"], runner, stamp, last[0], len(before), len(field), "betfair listMarketBook"))
                    found += 1
            conn.execute("INSERT OR IGNORE INTO field_snapshot (market_id, at_utc, runner_count, runners) "
                         "VALUES (?,?,?,?)", (m["market_id"], stamp, len(field), json.dumps(field)))
    return found
