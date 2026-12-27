"""The nine hard gates, defined here and nowhere else. All must pass for FUSION.

PROVISIONAL: the owner has named the gates but not given their rules. Every
number and meaning below is a placeholder to be confirmed.
"""
import os

QUORUM = 4                    # voting agents on the pick; SKEPTIC must also be present
SLOPE = (0.8, 1.2)            # calibration slope
PSI_MAX = 0.20                # input drift
BAND = (0.10, 0.75)           # fused win probability
FRESH_SECONDS = 30 * 60       # age of the agent reads
SKEPTIC_MARGIN = 0.10         # how far below fused the skeptic may sit
COVERAGE = 0.5                # share of the sport's own feature set with data


def stub_allowed():
    """Stub mode: off unless switched on. The app badges every screen while on."""
    return os.getenv("JEDI_ALLOW_STUB") == "1"

GATES = (
    ("mode", lambda c: c["mode_ok"]),  # stub reads count only when explicitly allowed
    ("quorum", lambda c: c["agents"] >= QUORUM and c["skeptic_p"] is not None),
    ("slope", lambda c: SLOPE[0] <= c["slope"] <= SLOPE[1]),
    ("psi", lambda c: c["psi"] <= PSI_MAX),
    ("band", lambda c: BAND[0] <= c["p"] <= BAND[1]),
    ("fresh", lambda c: 0 <= c["age"] <= FRESH_SECONDS),
    ("veto", lambda c: not c["vetoed"]),
    ("skeptic", lambda c: c["skeptic_p"] is not None and c["p"] - c["skeptic_p"] <= SKEPTIC_MARGIN),
    ("coverage", lambda c: c["coverage"] >= COVERAGE),
)


def failed(context):
    """Names of the gates that did not pass, in order."""
    return [name for name, passes in GATES if not passes(context)]
