"""Holding warnings (#149): option expiry, concentration, stale marks, FV gap.

Inputs are Decimal and dates. A missing input gives ``unavailable`` for that rule,
never a guessed value. Thresholds are passed in explicitly so tests pin them.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from . import RuleResult, unavailable


def _dec(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def expiry_warning(expiry: date | None, today: date, within_days: int) -> RuleResult:
    """Warn when an option expires within ``within_days`` calendar days (inclusive)."""
    if expiry is None:
        return unavailable("no expiry")
    days = (expiry - today).days
    if days < 0:
        return RuleResult("ok", None, {"days": days, "expired": True})
    if days <= within_days:
        return RuleResult("warning", None, {"days": days})
    return RuleResult("ok", None, {"days": days})


def concentration_warning(
    market_value: object, nav: object, target_pct: object
) -> RuleResult:
    """Warn when a holding's share of NAV exceeds its target percent (10 means 10%)."""
    mv, total, tgt = _dec(market_value), _dec(nav), _dec(target_pct)
    if mv is None or total is None or total <= 0:
        return unavailable("no NAV or market value")
    if tgt is None:
        return unavailable("no concentration target")
    weight = mv / total * Decimal(100)
    if weight > tgt:
        return RuleResult("warning", None, {"weight_pct": weight, "target_pct": tgt})
    return RuleResult("ok", None, {"weight_pct": weight, "target_pct": tgt})


def stale_mark_warning(
    mark_date: date | None, as_of: date, max_age_days: int
) -> RuleResult:
    """Warn when the mark is older than ``max_age_days``; no date is unavailable."""
    if mark_date is None:
        return unavailable("no mark")
    age = (as_of - mark_date).days
    if age > max_age_days:
        return RuleResult("warning", None, {"age_days": age})
    return RuleResult("ok", None, {"age_days": age})


def fv_gap_warning(mark: object, engine_fv: object, max_gap_pct: object) -> RuleResult:
    """Warn when |mark - engine FV| / |engine FV| exceeds ``max_gap_pct`` percent."""
    m, fv, lim = _dec(mark), _dec(engine_fv), _dec(max_gap_pct)
    if m is None or fv is None or fv == 0:
        return unavailable("no mark or engine fair value")
    if lim is None:
        return unavailable("no gap threshold")
    gap = (m - fv) / fv * Decimal(100)
    if abs(gap) > lim:
        return RuleResult("warning", None, {"gap_pct": gap})
    return RuleResult("ok", None, {"gap_pct": gap})
