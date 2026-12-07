"""Threshold alert rules (#147), ported from the legacy ``evaluate_alert``.

Conditions: ``above`` and ``below`` on price, ``change_pct_above`` on the absolute
percent change from the previous close. The threshold is a Decimal.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from . import RuleResult, unavailable

CONDITIONS = ("above", "below", "change_pct_above")


def _dec(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def evaluate_threshold(
    condition: Mapping[str, object],
    price: object,
    change_pct: object = None,
) -> RuleResult:
    """Evaluate one threshold rule. ``condition`` is e.g. ``{"above": "300"}``."""
    if len(condition) != 1:
        return unavailable("condition needs exactly one key")
    ((cond, raw_thr),) = condition.items()
    if cond not in CONDITIONS:
        return unavailable(f"unknown condition {cond}")
    thr = _dec(raw_thr)
    if thr is None:
        return unavailable("threshold is not a number")
    last = _dec(price)
    if last is None:
        return unavailable("no price")
    if cond == "above":
        hit = last > thr
    elif cond == "below":
        hit = last < thr
    else:
        chg = _dec(change_pct)
        if chg is None:
            return unavailable("no previous close")
        hit = abs(chg) > thr
    return RuleResult("triggered" if hit else "armed", None, {"price": last})
