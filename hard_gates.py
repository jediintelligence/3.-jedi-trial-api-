"""The nine hard gates, defined here and nowhere else. All must pass for FUSION.

PROVISIONAL: the owner has named the gates but not given their rules. Every
number and meaning below is a placeholder to be confirmed.
"""
QUORUM = 3                    # agents that must have read the pick
SLOPE = (0.8, 1.2)            # calibration slope
PSI_MAX = 0.20                # input drift
BAND = (0.10, 0.75)           # fused win probability
FRESH_SECONDS = 30 * 60       # age of the agent reads
SKEPTIC_MARGIN = 0.10         # how far below fused the skeptic may sit
COVERAGE = {"TB": 0.9, "HRN": 0.9, "GRY": 0.9}  # share of runners read, per sport

GATES = (
    ("mode", lambda c: c["mode_ok"]),  # stub reads count only when explicitly allowed
    ("quorum", lambda c: c["agents"] >= QUORUM),
    ("slope", lambda c: SLOPE[0] <= c["slope"] <= SLOPE[1]),
    ("psi", lambda c: c["psi"] <= PSI_MAX),
    ("band", lambda c: BAND[0] <= c["p"] <= BAND[1]),
    ("fresh", lambda c: 0 <= c["age"] <= FRESH_SECONDS),
    ("veto", lambda c: not c["vetoed"]),
    ("skeptic", lambda c: c["skeptic_p"] is not None and c["p"] - c["skeptic_p"] <= SKEPTIC_MARGIN),
    ("coverage", lambda c: c["sport"] in COVERAGE and c["coverage"] >= COVERAGE[c["sport"]]),
)


def failed(context):
    """Names of the gates that did not pass, in order."""
    return [name for name, passes in GATES if not passes(context)]
