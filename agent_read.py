"""Independent per-agent win probabilities.

STUB: there are no real agents or data feeds yet. StubReader makes repeatable
numbers from the market id and runner id. It never looks at a price, and the
numbers mean nothing. To wire real agents, give fetcher.parse an object with
the same read() method.
"""
import hashlib
from typing import NamedTuple, Protocol

SPORT_AGENTS = tuple(f"{sport}_{kind}" for sport in ("TB", "HRN", "GRY")
                     for kind in ("STRUCTURE", "FORM"))
SHARED_AGENTS = ("WEATHER", "LATEMAIL", "PRICE")
SKEPTIC = "SKEPTIC"  # read separately, never pooled

# Accepted by the owner. They need a racecard source: the price feed cannot fill
# any of them.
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
