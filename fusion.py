"""Blend the agents' reads with the market and decide whether to back the result."""
import math

import agent_read
import hard_gates

OVERROUND_WARN = 1.30  # a full book above this is logged, never refused
MIN_PRICED = 0.5       # share of runners priced before the market is used
BETA = 0.85            # weight on the market until a fitted sample exists
KELLY_FRACTION = 0.25  # PROVISIONAL staking: quarter Kelly,
MAX_STAKE = 1.0        # PROVISIONAL: never above this percent of bank


def separation_needed(field_size):
    return 1.25 if field_size <= 3 else 1.40 if field_size <= 9 else 1.55


PAPER_STAKE = 2.0  # dollars, flat, on every paper pick. The owner sets it: 1, then 3, then 2 for the side-by-side tests


def devig(prices):
    """(q, beta). prices: {selection_id: fair price or None} for every active runner,
    where 1/price is the average of the back and lay probabilities. A full book is
    normalised to 1, whatever it summed to. With some runners unpriced, the priced
    ones keep their own chances (scaled down only if they already pass 1): the
    unpriced runners still have a chance, so the priced ones must not take it."""
    priced = {s: p for s, p in prices.items() if p}
    if priced and len(priced) >= MIN_PRICED * len(prices):
        book = sum(1 / p for p in priced.values())
        if len(priced) < len(prices):
            book = max(book, 1.0)
        return {s: (1 / p) / book for s, p in priced.items()}, BETA
    return None, 0.0


def _logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def normalised(reads, runners):
    """Each agent as a distribution over the runners, summing to 1. An agent that
    did not read every runner has no such distribution and gets no vote."""
    out = {}
    for agent, read in reads.items():
        total = sum(read.values())
        if set(read) == set(runners) and total > 0:
            out[agent] = {s: p / total for s, p in read.items()}
    return out


def pool(reads, q, beta, weights=None, drift=None):
    """Log-odds pool of the agents, shrunk toward the market, summing to 1."""
    out = {}
    for s in {s for agent in reads.values() for s in agent}:
        found = [((weights or {}).get(name, 1.0), _logit(agent[s])) for name, agent in reads.items() if s in agent]
        total_weight = sum(w for w, _ in found)
        if not total_weight:
            continue
        z = sum(w * x for w, x in found) / total_weight
        if q and s in q:
            z = beta * _logit(q[s]) + (1 - beta) * z
        z += (drift or {}).get(s, 0.0)  # a small push, apart from the price level
        out[s] = 1 / (1 + math.exp(-z))
    total = sum(out.values())
    return {s: p / total for s, p in out.items()} if total else {}


def fuse(sport, prices, reads, now, taken=None):
    """None only if no agent read any priced runner. Otherwise a dict whose
    "fired" says whether the gates, separation and floor price all passed.
    prices are fair prices, for de-vigging; taken is what can be had (best back),
    for the price, floor and stake."""
    taken = prices if taken is None else taken
    q, beta = devig(prices)  # the back/lay mid; EV is worked against the back
    seen = {a: {s: p for s, p in r.items() if s in prices} for a, r in reads.probs.items()
            if (reads.weights or {}).get(a, 1.0) > 0}
    fused = pool(normalised(seen, prices), q, beta, reads.weights, reads.drift)
    ranked = sorted((s for s in fused if taken.get(s)), key=lambda s: (-fused[s], str(s)))
    if not ranked:
        return None
    pick = ranked[0]
    p, price = fused[pick], taken[pick]
    wanted = agent_read.FEATURES.get(sport, ())
    skeptic_p, case = (reads.skeptic_rule(pick, p, prices, taken) if reads.skeptic_rule
                       else (reads.skeptic.get(pick), None))
    failed = hard_gates.failed({
        "mode_ok": (hard_gates.stub_allowed() if reads.stub
                    else reads.calibrated or not hard_gates.CALIBRATION_EXISTS),
        "sport_agents": sum(pick in seen.get(a, {}) for a in agent_read.agents_for(sport)
                            if a not in agent_read.SHARED_AGENTS),
        "shared_agents": sum(pick in seen.get(a, {}) for a in agent_read.SHARED_AGENTS),
        "slope": reads.slope, "psi": reads.psi, "p": p,
        "age": (now - reads.as_of).total_seconds(),
        "vetoed": pick in reads.vetoed,
        "skeptic_p": skeptic_p,
        "coverage": len(reads.features & set(wanted)) / len(wanted) if wanted else 0.0,
    })
    if p / (1 / len(prices)) < separation_needed(len(prices)):
        failed.append("separation")
    floor = math.ceil(100 / p) / 100  # break-even price for this probability
    kelly = (p * price - 1) / (price - 1)
    stake = round(min(MAX_STAKE, max(0.0, kelly) * KELLY_FRACTION * 100), 2)
    below_floor = price < floor or stake <= 0
    if below_floor and hard_gates.CALIBRATION_EXISTS:
        failed.append("floor")
    elif not hard_gates.CALIBRATION_EXISTS:  # uncalibrated: a flat paper stake, never a Kelly one
        stake = PAPER_STAKE
    degraded = sum(pick in seen.get(a, {}) for a in agent_read.SHARED_AGENTS) < hard_gates.SHARED_QUORUM
    flags = ["DEGRADED"] if degraded else []
    if below_floor and not hard_gates.CALIBRATION_EXISTS:
        flags.append("BELOW_FLOOR")
    return {"flags": flags,
            "ratios": {s: fused[s] * len(prices) for s in fused},
            "selection_id": pick, "price": price, "confidence": round(p, 4),
            "floor_price": floor, "stake": stake, "failed": failed, "fired": not failed, "stub": reads.stub,
            "case": case}
