"""Release gate: nothing of the model's insides may be in what the browser downloads.

Run by tests/test_bundle.py, so the Render build (python -m pytest) fails on a hit.
The client has no build step: what is in static/ is what is served.
"""
import os
import re
import sys
from pathlib import Path

import agent_read
import fusion
import hard_gates

STATIC = Path(__file__).parent / "static"
TEXT = {".js", ".html", ".json", ".css", ".svg", ".txt", ".webmanifest", ".map", ".mjs"}

NAMES = (r"\b(BETA|SHARPNESS|OVERROUND\w*|MIN_PRICED|KELLY\w*|MAX_STAKE|SPORT_QUORUM|SHARED_QUORUM|"
         r"SKEPTIC_MARGIN|PSI_MAX|SLOPE|BAND|COVERAGE|FRESH_SECONDS|separation_needed)\b")
MODEL_IDS = r"(?i)\b(claude-[a-z0-9]|gpt-\d|gemini-\d|llama-?\d|mistral-|sonnet-\d|opus-\d|haiku-\d)"
PROMPTS = r"(?i)(\byou are (an?|the) |system prompt|your task is )"


def thresholds():
    """Weights and thresholds distinctive enough to grep as numbers. 0.5, 1, 2 and
    1800 are too common to mean anything; their names are caught instead."""
    values = [fusion.BETA, fusion.KELLY_FRACTION, fusion.OVERROUND_WARN, *hard_gates.SLOPE,
              hard_gates.PSI_MAX, *hard_gates.BAND, hard_gates.SKEPTIC_MARGIN, agent_read.SHARPNESS,
              *(fusion.separation_needed(n) for n in (3, 9, 10))]
    return {float(v) for v in values}


def protected_lines():
    """Long lines of the constitution and playbook, where those files are present."""
    lines = []
    for name in ("CONSTITUTION_PATH", "PLAYBOOK_PATH"):
        path = os.getenv(name)
        if path and os.path.isfile(path):
            lines += [s.strip() for s in Path(path).read_text().splitlines() if len(s.strip()) >= 30]
    return lines


def audit(root=STATIC, secrets=None):
    """["file:line: what", ...], empty when clean."""
    values, secrets = thresholds(), protected_lines() if secrets is None else secrets
    hits = []
    for path in sorted(p for p in Path(root).rglob("*") if p.is_file() and p.suffix in TEXT):
        for number, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            found = [f"server name {m.group(0)}" for m in re.finditer(NAMES, line)]
            found += [f"model id {m.group(0)}" for m in re.finditer(MODEL_IDS, line)]
            found += [f"prompt text {m.group(0)!r}" for m in re.finditer(PROMPTS, line)]
            found += ["constitution or playbook text" for s in secrets if s in line]
            if path.suffix in {".js", ".mjs", ".json", ".html", ".map"}:  # CSS numbers are styling
                code = re.sub(r'\s(d|points)="[^"]*"', "", line)  # SVG drawing coordinates
                found += [f"threshold {m.group(0)}" for m in re.finditer(r"(?<![\w.])\d*\.\d+(?![\w.])", code)
                          if float(m.group(0)) in values]
            hits += [f"{path.name}:{number}: {what}" for what in found]
    return hits


if __name__ == "__main__":
    result = audit()
    print("\n".join(result) or "clean")
    sys.exit(1 if result else 0)
