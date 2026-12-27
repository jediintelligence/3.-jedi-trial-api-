"""The nine hard gates, defined here and nowhere else. All must pass for FUSION.

PROVISIONAL: the owner has named the gates but not given their rules. Every
number and meaning below is a placeholder to be confirmed.
"""
import os

SPORT_QUORUM = 2              # both of the sport's own agents on the pick
SHARED_QUORUM = 1             # one of WEATHER, LATEMAIL; with neither, passes flagged DEGRADED
                              # SKEPTIC is mandatory
SLOPE = (0.8, 1.2)            # calibration slope
PSI_MAX = 0.20                # input drift
BAND = (0.10, 0.75)           # fused win probability
FRESH_SECONDS = 30 * 60       # age of the agent reads
SKEPTIC_MARGIN = 0.10         # how far below fused the skeptic may sit
COVERAGE = 0.5                # share of the sport's own feature set with data
CALIBRATION_EXISTS = False    # until it does, UNCALIBRATED reads pass mode, flagged


def stub_allowed():
    """Stub mode: off unless switched on. The app badges every screen while on."""
    return os.getenv("JEDI_ALLOW_STUB") == "1"

GATES = (
    ("mode", lambda c: c["mode_ok"]),  # uncalibrated reads fail only once calibration exists
    ("quorum", lambda c: c["sport_agents"] >= SPORT_QUORUM and c["skeptic_p"] is not None),
    # Unmeasured slope and psi pass only while no calibration exists; the app flags it.
    ("slope", lambda c: not CALIBRATION_EXISTS if c["slope"] is None else SLOPE[0] <= c["slope"] <= SLOPE[1]),
    ("psi", lambda c: not CALIBRATION_EXISTS if c["psi"] is None else c["psi"] <= PSI_MAX),
    ("band", lambda c: BAND[0] <= c["p"] <= BAND[1]),
    ("fresh", lambda c: 0 <= c["age"] <= FRESH_SECONDS),
    ("veto", lambda c: not c["vetoed"]),
    ("skeptic", lambda c: c["skeptic_p"] is not None and c["p"] - c["skeptic_p"] <= SKEPTIC_MARGIN),
    ("coverage", lambda c: c["coverage"] >= COVERAGE),
)


# Checked alongside the nine; either one also blocks a pick.
EXTRA_CHECKS = ("separation", "floor")


def failed(context):
    """Names of the gates that did not pass, in order."""
    return [name for name, passes in GATES if not passes(context)]
