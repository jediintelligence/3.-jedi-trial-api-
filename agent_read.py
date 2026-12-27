"""Independent per-agent win probabilities.

RacecardReader reads Betfair's racecard. Its rules are UNFITTED: chosen by hand,
never tested against results, so its reads are not calibrated and cannot fire a
pick. No agent sees a price or another agent's answer. An agent without the
fields it needs gives no read. StubReader (behind JEDI_ALLOW_STUB) makes
repeatable meaningless numbers, for comparison only.
"""
import hashlib
import math
from typing import NamedTuple, Protocol

import hard_gates
import racecard

SPORT_AGENTS = tuple(f"{sport}_{kind}" for sport in ("TB", "HRN", "GRY")
                     for kind in ("STRUCTURE", "FORM"))
SHARED_AGENTS = ("WEATHER", "LATEMAIL", "PRICE")
SKEPTIC = "SKEPTIC"  # read separately, never pooled

# Accepted by the owner. racecard.py fills some of them.
FEATURES = {
    "TB": ("barrier", "weight", "jockey", "distance", "track_condition", "recent_form"),
    "HRN": ("draw", "driver", "gait", "distance", "mile_rate", "recent_form"),
    "GRY": ("box", "split_time", "distance", "weight", "best_time", "recent_form"),
}


def agents_for(sport):
    """The agents that vote on a race of this sport."""
    return (f"{sport}_STRUCTURE", f"{sport}_FORM") + SHARED_AGENTS


class Reads(NamedTuple):
    probs: dict      # {voting agent: {selection_id: win probability}}
    skeptic: dict    # {selection_id: SKEPTIC's probability}
    vetoed: set      # selection ids an agent has ruled out
    features: set    # names from FEATURES[sport] that had data
    slope: float     # calibration slope of the agents
    psi: float       # population stability index of their inputs
    as_of: object    # aware datetime the reads were made
    stub: bool
    calibrated: bool = False  # slope and psi are measured and the rules are tested


class AgentReader(Protocol):
    def read(self, market_id: str, sport: str, selection_ids: list, now) -> Reads: ...


def _unit(*parts):
    digest = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:6], "big") / 2 ** 48


class StubReader:
    """STUB. Deterministic placeholder values."""

    def read(self, market_id, sport, selection_ids, now):
        def spread(agent):
            raw = {s: 0.05 + _unit("STUB", market_id, s, agent) ** 3 for s in selection_ids}
            total = sum(raw.values())
            return {s: v / total for s, v in raw.items()}

        return Reads(
            probs={a: spread(a) for a in agents_for(sport)},
            skeptic=spread(SKEPTIC),
            vetoed={s for s in selection_ids if _unit("STUB", market_id, s, "veto") < 0.05},
            features={f for f in FEATURES.get(sport, ())
                      if _unit("STUB", market_id, f, "feature") < 0.75},
            slope=0.9 + 0.2 * _unit("STUB", market_id, "slope"),
            psi=0.15 * _unit("STUB", market_id, "psi"),
            as_of=now, stub=True)


SHARPNESS = 0.25  # UNFITTED: how hard a score moves the probability off even


def _standard(values):
    """z-scores; a missing value is treated as average."""
    known = [v for v in values.values() if v is not None]
    mean = sum(known) / len(known)
    sd = math.sqrt(sum((v - mean) ** 2 for v in known) / len(known))
    return {s: 0.0 if v is None or not sd else (v - mean) / sd for s, v in values.items()}


def _probabilities(rows, scorers):
    """{selection_id: p} from lower-is-better fields, or None without the data.
    Each field must be known for at least half the field and differ somewhere."""
    used = []
    for scorer in scorers:
        values = {r["selection_id"]: scorer(r) for r in rows}
        known = [v for v in values.values() if v is not None]
        if len(known) * 2 >= len(rows) and len(set(known)) > 1:
            used.append(_standard(values))
    if len(used) < len(scorers):
        return None
    raw = {s: math.exp(-SHARPNESS * sum(z[s] for z in used) / len(used)) for s in used[0]}
    total = sum(raw.values())
    return {s: v / total for s, v in raw.items()}


def _barrier(row):
    return row["barrier"]


def _weight(row):
    return row["weight"]


def _recent_form(row):
    return row["form_record"] and row["form_record"]["recent_average"]


# Each agent's rule: the only fields it looks at. An agent with no rule cannot
# read: the racecard carries no weather or track, no late mail and no price, and
# SKEPTIC has not been given a rule.
RULES = {
    "TB_STRUCTURE": (_barrier, _weight),
    "TB_FORM": (_recent_form,),
    "HRN_STRUCTURE": (_barrier,),
    "HRN_FORM": (_recent_form,),
    "GRY_STRUCTURE": (_barrier,),
    "GRY_FORM": (_recent_form,),
}
# feature name -> racecard row field, where the source has it at all
SOURCE = {"barrier": "barrier", "draw": "barrier", "box": "barrier", "weight": "weight",
          "jockey": "jockey", "driver": "jockey", "recent_form": "form_record"}


class RacecardReader:
    def __init__(self, details, names=None):
        self._details, self._names = details, names or {}

    def read(self, market_id, sport, selection_ids, now):
        try:
            rows = [r for r in racecard.runners(sport, self._details[market_id])
                    if r["selection_id"] in selection_ids]
        except Exception:
            rows = []  # racecard.store logs the parse failure
        probs, features = {}, set()
        if rows and len(rows) == len(selection_ids):
            for agent in agents_for(sport):
                read = _probabilities(rows, RULES[agent]) if agent in RULES else None
                if read:
                    probs[agent] = read
            features = {f for f, field in SOURCE.items()
                        if f in FEATURES.get(sport, ()) and any(r[field] is not None for r in rows)}
            if racecard.race(self._names.get(market_id))[1]:
                features.add("distance")
        return Reads(probs, {}, set(), features, None, None, now, stub=False)


def reader_for(details, names=None):
    return StubReader() if hard_gates.stub_allowed() else RacecardReader(details, names)
