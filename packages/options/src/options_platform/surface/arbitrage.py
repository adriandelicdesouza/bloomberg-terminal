"""Structural no-arbitrage checks for option chains and volatility surfaces (#680).

Pure, typed checks over market mids and implied-vol slices:
- Put-call parity: C - P = D * (F - K)
- Vertical spread monotonicity: calls non-increasing in K; puts non-decreasing in K
- Calendar total variance: w = iv^2 * T non-decreasing in T

Floats throughout: this is analytics output, not an authoritative price.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class ParityDisparity:
    strike: float
    call_mid: float
    put_mid: float
    residual: float
    implied_forward: float


@dataclass(frozen=True)
class VerticalDisparity:
    right: str
    low_strike: float
    high_strike: float
    low_mid: float
    high_mid: float
    violation: float


@dataclass(frozen=True)
class CalendarDisparity:
    right: str
    strike: float
    near_expiry: str
    far_expiry: str
    near_val: float
    far_val: float
    violation: float


def check_put_call_parity(
    pairs: Sequence[tuple[float, float, float]],
    forward: float,
    discount_factor: float,
    *,
    tolerance: float = 0.05,
) -> list[ParityDisparity]:
    """Flag strikes where |C - P - D * (F - K)| > tolerance.

    ``pairs`` is a sequence of ``(strike, call_mid, put_mid)``.
    ``discount_factor`` is ``exp(-r * T)`` and must be positive.
    """
    if discount_factor <= 0:
        raise ValueError("discount_factor must be positive")
    if tolerance < 0:
        raise ValueError("tolerance must be non-negative")

    disparities: list[ParityDisparity] = []
    for strike, call_mid, put_mid in pairs:
        residual = (call_mid - put_mid) - discount_factor * (forward - strike)
        if abs(residual) > tolerance:
            implied_forward = strike + (call_mid - put_mid) / discount_factor
            disparities.append(
                ParityDisparity(
                    strike=float(strike),
                    call_mid=float(call_mid),
                    put_mid=float(put_mid),
                    residual=float(residual),
                    implied_forward=float(implied_forward),
                )
            )
    return disparities


def _normalize_right(right: str) -> str:
    r = right.strip().upper()
    if r in ("C", "CALL"):
        return "C"
    if r in ("P", "PUT"):
        return "P"
    raise ValueError(f"invalid option right: {right!r}")


def check_vertical_monotonicity(
    quotes: Sequence[tuple[float, float]],
    right: str,
    *,
    tolerance: float = 0.01,
) -> list[VerticalDisparity]:
    """Flag adjacent strike pairs violating monotonicity.

    ``quotes`` is a sequence of ``(strike, mid)``.
    Calls must be non-increasing in strike (C(K_hi) <= C(K_lo) + tolerance).
    Puts must be non-decreasing in strike (P(K_lo) <= P(K_hi) + tolerance).
    """
    if tolerance < 0:
        raise ValueError("tolerance must be non-negative")
    norm_right = _normalize_right(right)
    ordered = sorted(quotes, key=lambda q: q[0])

    disparities: list[VerticalDisparity] = []
    for (k_lo, mid_lo), (k_hi, mid_hi) in zip(ordered, ordered[1:], strict=False):
        if k_hi <= k_lo:
            continue
        if norm_right == "C":
            violation = mid_hi - mid_lo
        else:
            violation = mid_lo - mid_hi
        if violation > tolerance:
            disparities.append(
                VerticalDisparity(
                    right=norm_right,
                    low_strike=float(k_lo),
                    high_strike=float(k_hi),
                    low_mid=float(mid_lo),
                    high_mid=float(mid_hi),
                    violation=float(violation),
                )
            )
    return disparities


def check_calendar_total_variance(
    slices: Sequence[tuple[str, float, float]],
    *,
    right: str = "ATM",
    strike: float = 0.0,
    tolerance: float = 1e-6,
) -> list[CalendarDisparity]:
    """Flag consecutive expiries where total variance w = iv^2 * T decreases.

    ``slices`` is a sequence of ``(expiry_label, expiry_years, iv)``.
    """
    if tolerance < 0:
        raise ValueError("tolerance must be non-negative")
    for _, t_years, iv in slices:
        if t_years <= 0:
            raise ValueError("expiry_years must be positive")
        if iv < 0:
            raise ValueError("iv must be non-negative")

    ordered = sorted(slices, key=lambda s: s[1])
    disparities: list[CalendarDisparity] = []
    for (exp1, t1, iv1), (exp2, t2, iv2) in zip(ordered, ordered[1:], strict=False):
        if t2 <= t1:
            continue
        w1 = iv1 * iv1 * t1
        w2 = iv2 * iv2 * t2
        violation = w1 - w2
        if violation > tolerance:
            disparities.append(
                CalendarDisparity(
                    right=right,
                    strike=float(strike),
                    near_expiry=exp1,
                    far_expiry=exp2,
                    near_val=float(w1),
                    far_val=float(w2),
                    violation=float(violation),
                )
            )
    return disparities
