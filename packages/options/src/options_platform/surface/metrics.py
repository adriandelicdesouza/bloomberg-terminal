"""Surface grid, derived metrics and price density (#109, D19a.5/D19a.6).

Grid: tenors 1W, 1M, 2M, 3M, 6M, 1Y (ACT/365) crossed with the deltas 10P, 25P, 50, 25C, 10C.
Delta is the forward (undiscounted) call delta of the fitted smile, with a put's delta mapped to
its call-delta equivalent (put delta p is call delta 1 + p). Each strike for a delta is solved on
the surface, so the smile is respected.

Every grid point carries an ``extrapolated`` flag when its tenor lies beyond the last listed
expiry, so the UI can shade it. A point with no solution is None, never a made-up value.

IV rank and percentile need 252 stored observations (one year); before that they report
``warming_up``. Floats throughout (analytics output).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq
from scipy.stats import norm

from options_platform.surface.svi import VolSurface

TRADING_DAYS = 252
RANK_WINDOW_DAYS = 252
TENORS_YEARS: dict[str, float] = {
    "1W": 7 / 365,
    "1M": 30 / 365,
    "2M": 61 / 365,
    "3M": 91 / 365,
    "6M": 182 / 365,
    "1Y": 365 / 365,
}
# Label -> call delta (a put delta p is the call delta 1 + p).
DELTAS: dict[str, float] = {"10P": 0.90, "25P": 0.75, "50": 0.50, "25C": 0.25, "10C": 0.10}
# Strike search range in log-forward-moneyness for a delta solve.
_DELTA_SEARCH = (-4.0, 4.0)


@dataclass(frozen=True)
class GridPoint:
    iv: float | None
    extrapolated: bool


def _forward_call_delta(k: float, w: float) -> float:
    d1 = (-k + 0.5 * w) / math.sqrt(w)
    return float(norm.cdf(d1))


def strike_for_call_delta(
    surface: VolSurface, expiry_years: float, call_delta: float
) -> float | None:
    """Log-forward-moneyness whose smile delta equals ``call_delta``, or None if none in range."""

    def f(k: float) -> float:
        w = float(surface.total_variance_at(k, expiry_years))
        return _forward_call_delta(k, w) - call_delta

    lo, hi = _DELTA_SEARCH
    try:
        f_lo, f_hi = f(lo), f(hi)
    except (ValueError, ZeroDivisionError):
        return None
    if f_lo * f_hi > 0:
        return None
    return float(brentq(f, lo, hi, xtol=1e-10))


def vol_grid(surface: VolSurface) -> dict[str, dict[str, GridPoint]]:
    """{tenor: {delta label: GridPoint}} for the standard tenors and deltas."""
    grid: dict[str, dict[str, GridPoint]] = {}
    for tenor, t in TENORS_YEARS.items():
        extrap = surface.is_extrapolated(t)
        in_range = surface.expiries[0] <= t
        row: dict[str, GridPoint] = {}
        for label, cd in DELTAS.items():
            iv = None
            if in_range:
                k = strike_for_call_delta(surface, t, cd)
                if k is not None:
                    iv = float(surface.implied_vol_at(k, t))
            row[label] = GridPoint(iv=iv, extrapolated=extrap)
        grid[tenor] = row
    return grid


def atm_iv(surface: VolSurface, expiry_years: float) -> float:
    return float(surface.implied_vol_at(0.0, expiry_years))


def risk_reversal_and_fly(surface: VolSurface, expiry_years: float) -> dict[str, float | None]:
    """25-delta risk reversal (25C minus 25P) and butterfly (average of wings minus ATM-delta)."""
    ks = {
        lab: strike_for_call_delta(surface, expiry_years, DELTAS[lab])
        for lab in ("25P", "25C", "50")
    }
    if any(v is None for v in ks.values()):
        return {"risk_reversal_25d": None, "butterfly_25d": None}
    iv25c = float(surface.implied_vol_at(ks["25C"], expiry_years))
    iv25p = float(surface.implied_vol_at(ks["25P"], expiry_years))
    iv50 = float(surface.implied_vol_at(ks["50"], expiry_years))
    return {
        "risk_reversal_25d": iv25c - iv25p,
        "butterfly_25d": 0.5 * (iv25c + iv25p) - iv50,
    }


def expected_move(spot: float, iv: float, expiry_years: float) -> float:
    """One-standard-deviation move to expiry: spot * IV * sqrt(T)."""
    if spot <= 0 or iv < 0 or expiry_years <= 0:
        raise ValueError("spot and expiry must be positive, IV non-negative")
    return spot * iv * math.sqrt(expiry_years)


def historical_vol(closes: Sequence[float], window: int = 20) -> float | None:
    """Annualised close-to-close vol over the last ``window`` log returns, or None if too short."""
    if window < 2 or len(closes) < window + 1 or any(c <= 0 for c in closes):
        return None
    arr = np.asarray(closes[-(window + 1) :], dtype=float)
    rets = np.diff(np.log(arr))
    return float(np.std(rets, ddof=1) * math.sqrt(TRADING_DAYS))


@dataclass(frozen=True)
class IVRank:
    status: str  # "ok" or "warming_up"
    days: int
    rank: float | None  # 0-100 position in the one-year range
    percentile: float | None  # 0-100 share of the one-year history at or below current


def iv_rank_percentile(history: Sequence[float], current: float) -> IVRank:
    """IV rank and percentile over the last 252 stored IV30 observations."""
    days = len(history)
    if days < RANK_WINDOW_DAYS:
        return IVRank(status="warming_up", days=days, rank=None, percentile=None)
    window = np.asarray(history[-RANK_WINDOW_DAYS:], dtype=float)
    lo, hi = float(window.min()), float(window.max())
    rank = 100.0 * (current - lo) / (hi - lo) if hi > lo else 50.0
    percentile = 100.0 * float(np.mean(window <= current))
    return IVRank(status="ok", days=days, rank=rank, percentile=percentile)


def price_density(
    surface: VolSurface,
    expiry_years: float,
    rate: float,
    *,
    k_half_width: float = 3.0,
    points: int = 1201,
) -> tuple[np.ndarray, np.ndarray]:
    """Risk-neutral density of the terminal forward price, Breeden-Litzenberger on the surface.

    Returns (strikes, density) on a grid of log-forward-moneyness in [-k_half_width, k_half_width].
    The forward is taken from the nearest listed expiry (exact at a listed expiry; interpolated
    in between via total variance). Density = exp(rT) d2C/dK2 with C the Black call on the surface
    IVs. Negative values here are a sign of arbitrage, so callers should check the sign.
    """
    if expiry_years < surface.expiries[0] or expiry_years >= surface.expiries[-1]:
        raise ValueError("density only inside the listed expiries")
    idx = int(np.argmin([abs(t - expiry_years) for t in surface.expiries]))
    fwd = surface.slices[idx].forward
    ks = np.linspace(-k_half_width, k_half_width, points)
    w = np.asarray(surface.total_variance_at(ks, expiry_years), dtype=float)
    iv = np.sqrt(np.maximum(w, 1e-12) / expiry_years)
    K = fwd * np.exp(ks)
    t = expiry_years
    d1 = (np.log(fwd / K) + 0.5 * iv * iv * t) / (iv * math.sqrt(t))
    d2 = d1 - iv * math.sqrt(t)
    call = math.exp(-rate * t) * (fwd * norm.cdf(d1) - K * norm.cdf(d2))
    # K is exponential in k, so the spacing is not uniform: differentiate on the actual K grid.
    density = math.exp(rate * t) * np.gradient(np.gradient(call, K), K)
    return K, density
