"""Confluence verdict: several signal families, each scored, combined with agreement.

Replaces the three-status count (``runner.verdict``). Each family gives a score in
[-1, +1]: -1 is a full short signal, +1 a full long, 0 neutral. A family with no data is
left out and is never counted as neutral.

- The composite is the weighted mean of the scored families.
- Agreement is the share of scored families whose sign matches the composite's sign.
- A verdict needs a composite past the threshold, enough scored families, and agreement
  above the minimum. Otherwise it is NEUTRAL, or INSUFFICIENT DATA when fewer than
  MIN_FAMILIES families have data.

Pure functions on Decimal: the browser shows what this returns and computes nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal as D

ONE = D(1)
ZERO = D(0)
MIN_FAMILIES = 2
COMPOSITE_THRESHOLD = D("0.25")  # |composite| needed for a directional verdict
AGREEMENT_MIN = D("0.67")  # share of scored families that must point the same way
FAMILY_FLAT = D("0.25")  # |score| below this is FLAT for the family's own status

# Relative weights. Valuation and belief are the two views that use the engine's value;
# trend and momentum are the market's own evidence. Weights are stated, not fitted.
WEIGHTS = {
    "valuation": D("0.35"),
    "belief": D("0.20"),
    "trend": D("0.25"),
    "momentum": D("0.20"),
}


def clip(x: D) -> D:
    return max(-ONE, min(ONE, x))


def valuation_score(gap: D) -> D:
    """Fair value against price as a fraction. A 50% gap is a full score."""
    return clip(gap / D("0.5"))


def belief_score(price: D, p10: D, p50: D, p90: D) -> D:
    """Where the price sits in the engine band. Below the median is long.

    A price at p10 or below scores +1, at p90 or above scores -1.
    """
    if p90 <= p10:
        return ZERO
    half = (p90 - p10) / 2
    return clip((p50 - price) / half)


def trend_score(distance: D) -> D:
    """Price against its 200-day average. A 10% move is a full score."""
    return clip(distance / D("0.10"))


def momentum_score(ret_12_1: D) -> D:
    """Twelve-month return, skipping the last month. A 25% move is a full score."""
    return clip(ret_12_1 / D("0.25"))


def status_of(score: D) -> str:
    if score >= FAMILY_FLAT:
        return "LONG"
    if score <= -FAMILY_FLAT:
        return "SHORT"
    return "FLAT"


@dataclass(frozen=True)
class Family:
    key: str
    score: D | None  # None: no data, left out of the verdict
    reason: str | None = None


@dataclass(frozen=True)
class Verdict:
    verdict: str
    composite: D | None
    agreement: D | None
    scored: int
    total: int


def combine(families: list[Family]) -> Verdict:
    scored = [f for f in families if f.score is not None]
    total = len(families)
    if len(scored) < MIN_FAMILIES:
        return Verdict("INSUFFICIENT DATA", None, None, len(scored), total)
    weight_sum = sum((WEIGHTS[f.key] for f in scored), ZERO)
    composite = sum((WEIGHTS[f.key] * f.score for f in scored), ZERO) / weight_sum
    sign = ONE if composite > 0 else -ONE if composite < 0 else ZERO
    same = sum(
        1 for f in scored if (f.score > 0 and sign > 0) or (f.score < 0 and sign < 0)
    )
    agreement = D(same) / D(len(scored))
    if abs(composite) < COMPOSITE_THRESHOLD or agreement < AGREEMENT_MIN:
        verdict = "NEUTRAL"
    elif composite > 0:
        verdict = "LONG"
    else:
        verdict = "SHORT"
    return Verdict(verdict, composite, agreement, len(scored), total)
