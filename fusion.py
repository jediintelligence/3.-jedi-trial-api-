"""Blend the agents' reads with the market and decide whether to back the result."""
import math
import os

import hard_gates

OVERROUND = (1.00, 1.30)
BETA = 0.5             # PROVISIONAL: weight on the market when its book is usable
KELLY_FRACTION = 0.25  # PROVISIONAL staking: quarter Kelly,
MAX_STAKE = 1.0        # PROVISIONAL: never above this percent of bank


def separation_needed(field_size):
    return 1.25 if field_size <= 3 else 1.40 if field_size <= 9 else 1.55


def devig(prices):
    """(q, beta). prices: {selection_id: price or None} for every active runner."""
    if prices and all(prices.values()):
        book = sum(1 / p for p in prices.values())
        if OVERROUND[0] <= book <= OVERROUND[1]:
            return {s: (1 / p) / book for s, p in prices.items()}, BETA
    return None, 0.0


def _logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def pool(reads, q, beta):
    """Log-odds pool of the agents, shrunk toward the market, summing to 1."""
    out = {}
    for s in {s for agent in reads.values() for s in agent}:
        logits = [_logit(agent[s]) for agent in reads.values() if s in agent]
        z = sum(logits) / len(logits)
        if q:
            z = beta * _logit(q[s]) + (1 - beta) * z
        out[s] = 1 / (1 + math.exp(-z))
    total = sum(out.values())
    return {s: p / total for s, p in out.items()} if total else {}


def fuse(sport, prices, reads, now):
    """None only if no agent read any priced runner. Otherwise a dict whose
    "fired" says whether the gates, separation and floor price all passed."""
    q, beta = devig(prices)
    seen = {a: {s: p for s, p in r.items() if s in prices} for a, r in reads.probs.items()}
    fused = pool(seen, q, beta)
    ranked = sorted((s for s in fused if prices.get(s)), key=lambda s: (-fused[s], str(s)))
    if not ranked:
        return None
    pick = ranked[0]
    p, price = fused[pick], prices[pick]
    others = [v for s, v in fused.items() if s != pick]
    covered = sum(1 for s in prices if sum(s in r for r in seen.values()) >= hard_gates.QUORUM)
    failed = hard_gates.failed({
        "mode_ok": not reads.stub or os.getenv("JEDI_ALLOW_STUB") == "1",
        "agents": sum(pick in r for r in seen.values()),
        "slope": reads.slope, "psi": reads.psi, "p": p,
        "age": (now - reads.as_of).total_seconds(),
        "vetoed": pick in reads.vetoed,
        "skeptic_p": reads.skeptic.get(pick),
        "sport": sport, "coverage": covered / len(prices),
    })
    if not others or p < separation_needed(len(prices)) * max(others):
        failed.append("separation")
    floor = math.ceil(100 / p) / 100  # break-even price for this probability
    kelly = (p * price - 1) / (price - 1)
    stake = round(min(MAX_STAKE, max(0.0, kelly) * KELLY_FRACTION * 100), 2)
    if price < floor or stake <= 0:
        failed.append("floor")
    return {"selection_id": pick, "price": price, "confidence": round(p, 4),
            "floor_price": floor, "stake": stake, "failed": failed, "fired": not failed}
