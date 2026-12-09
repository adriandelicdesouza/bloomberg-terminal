"""SVI slice fits, no-arbitrage checks and the surface container (#108, D19a.2, D19a.3).

Raw SVI for one expiry, in log-forward-moneyness k = ln(K/F) and total variance w = iv^2 * T:

    w(k) = a + b * (rho * (k - m) + sqrt((k - m)^2 + sigma^2))

Checks, run on the observed k range for the whole surface:
- butterfly (density positivity, Gatheral-Jacquier): g(k) >= 0 and w(k) >= 0 on the grid;
- calendar: for consecutive expiries T1 < T2, w(k, T2) >= w(k, T1) on the grid.

A slice whose fit misses ``MAX_FIT_RMSE`` in total variance, or any failed check, makes the whole
surface ``raw_interp``: linear interpolation of the observed quotes, labelled as such. Local vol
needs an ``svi`` surface (see ``localvol``). The global SSVI fit lives in ``ssvi`` and returns the
same ``VolSurface`` container with model ``ssvi``; it falls back to ``raw_interp`` in the same way.

Floats throughout: this is analytics output, not an authoritative price.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from scipy.optimize import least_squares

# Largest accepted RMSE of the fit in total variance on the slice's own points.
MAX_FIT_RMSE = 5e-4
# A slice needs at least this many quotes to fit five parameters with some slack.
MIN_SLICE_POINTS = 5
# Tolerance for the arbitrage checks (a small negative g from rounding is not an arbitrage).
ARBITRAGE_TOLERANCE = 1e-9
# Grid points used for the arbitrage checks across the observed k range.
CHECK_GRID_POINTS = 401

Model = Literal["svi", "ssvi", "raw_interp"]

_BOUNDS_LO = np.array([-1.0, 1e-8, -0.999, -2.0, 1e-4])
_BOUNDS_HI = np.array([2.0, 5.0, 0.999, 2.0, 3.0])


@dataclass(frozen=True)
class SVIParams:
    a: float
    b: float
    rho: float
    m: float
    sigma: float

    def total_variance(self, k):
        k = np.asarray(k, dtype=float)
        return self.a + self.b * (
            self.rho * (k - self.m) + np.sqrt((k - self.m) ** 2 + self.sigma**2)
        )

    def w_k(self, k):
        k = np.asarray(k, dtype=float)
        root = np.sqrt((k - self.m) ** 2 + self.sigma**2)
        return self.b * (self.rho + (k - self.m) / root)

    def w_kk(self, k):
        k = np.asarray(k, dtype=float)
        root = np.sqrt((k - self.m) ** 2 + self.sigma**2)
        return self.b * self.sigma**2 / root**3

    def butterfly_g(self, k):
        """Density positivity function g(k) (Gatheral-Jacquier 2014). g >= 0 means no butterfly."""
        k = np.asarray(k, dtype=float)
        w = self.total_variance(k)
        w1 = self.w_k(k)
        w2 = self.w_kk(k)
        return (1 - k * w1 / (2 * w)) ** 2 - (w1**2 / 4) * (1 / w + 0.25) + w2 / 2


def _initial_guesses(k: np.ndarray, w: np.ndarray) -> list[np.ndarray]:
    m0 = float(k[int(np.argmin(w))])
    a0 = float(np.min(w)) * 0.5
    guesses = []
    for rho0 in (-0.7, 0.0, 0.7):
        for sigma0 in (0.1, 0.5):
            guesses.append(np.array([a0, 0.2, rho0, m0, sigma0]))
    return guesses


def fit_svi_slice(k: Sequence[float], w: Sequence[float]) -> tuple[SVIParams, float]:
    """Fit raw SVI to total variance points. Returns (params, RMSE in total variance).

    Raises ``ValueError`` for too few points or non-positive total variance.
    """
    kk = np.asarray(k, dtype=float)
    ww = np.asarray(w, dtype=float)
    if kk.size < MIN_SLICE_POINTS:
        raise ValueError(f"SVI needs at least {MIN_SLICE_POINTS} points, got {kk.size}")
    if np.any(ww <= 0) or not np.all(np.isfinite(ww)):
        raise ValueError("total variance must be positive and finite")

    def resid(x: np.ndarray) -> np.ndarray:
        p = SVIParams(*x)
        return p.total_variance(kk) - ww

    best = None
    for x0 in _initial_guesses(kk, ww):
        x0 = np.clip(x0, _BOUNDS_LO + 1e-9, _BOUNDS_HI - 1e-9)
        res = least_squares(resid, x0, bounds=(_BOUNDS_LO, _BOUNDS_HI), xtol=1e-12, ftol=1e-12)
        if best is None or res.cost < best.cost:
            best = res
    params = SVIParams(*(float(v) for v in best.x))
    rmse = float(math.sqrt(np.mean(resid(best.x) ** 2)))
    return params, rmse


def butterfly_violation(params: SVIParams, k_grid: np.ndarray) -> str | None:
    """None when the slice has no butterfly on the grid, else a reason."""
    w = params.total_variance(k_grid)
    if np.any(w <= 0):
        return "negative total variance"
    if np.min(params.butterfly_g(k_grid)) < -ARBITRAGE_TOLERANCE:
        return "butterfly arbitrage (density negative)"
    return None


@dataclass(frozen=True)
class SliceInput:
    expiry_years: float
    forward: float
    strikes: tuple[float, ...]
    ivs: tuple[float, ...]


@dataclass(frozen=True)
class ExpirySlice:
    expiry_years: float
    forward: float
    strikes: tuple[float, ...]
    log_moneyness: tuple[float, ...]
    total_variance: tuple[float, ...]
    params: SVIParams | None
    fit_rmse: float | None
    reasons: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class VolSurface:
    model: Model
    slices: tuple[ExpirySlice, ...]
    reasons: tuple[str, ...]
    k_range: tuple[float, float]
    # Set only when model == "ssvi": the global fit (see ``ssvi.SSVIFit``).
    ssvi: object | None = None

    @property
    def passed(self) -> bool:
        return self.model in ("svi", "ssvi")

    @property
    def expiries(self) -> tuple[float, ...]:
        return tuple(s.expiry_years for s in self.slices)

    def is_extrapolated(self, expiry_years: float) -> bool:
        """True beyond the last listed expiry: total variance is held flat there."""
        return expiry_years > self.slices[-1].expiry_years

    def total_variance_at(self, k, expiry_years: float):
        """Total variance at log-forward-moneyness k and time T.

        Between listed expiries it is linear in T at fixed k. Beyond the last expiry it is flat in
        total variance (flagged by ``is_extrapolated``). Before the first expiry it is linear
        from zero at T = 0.
        """
        k_arr = np.atleast_1d(np.asarray(k, dtype=float))
        ts = self.expiries
        if expiry_years <= 0:
            raise ValueError("expiry must be positive")
        if expiry_years >= ts[-1]:
            out = self._slice_w(-1, k_arr)
        elif expiry_years <= ts[0]:
            out = self._slice_w(0, k_arr) * (expiry_years / ts[0])
        else:
            j = int(np.searchsorted(ts, expiry_years, side="right")) - 1
            lam = (expiry_years - ts[j]) / (ts[j + 1] - ts[j])
            out = (1 - lam) * self._slice_w(j, k_arr) + lam * self._slice_w(j + 1, k_arr)
        return out if np.ndim(k) else float(out[0])

    def _slice_w(self, idx: int, k: np.ndarray) -> np.ndarray:
        s = self.slices[idx]
        if s.params is not None and self.model == "svi":
            return np.asarray(s.params.total_variance(k), dtype=float)
        if self.model == "ssvi" and self.ssvi is not None:
            return np.asarray(self.ssvi.slice_total_variance(idx, k), dtype=float)
        return np.interp(k, s.log_moneyness, s.total_variance)

    def implied_vol_at(self, k, expiry_years: float):
        t = expiry_years
        w = self.total_variance_at(k, t)
        return np.sqrt(np.maximum(w, 0.0) / t) if np.ndim(k) else math.sqrt(max(w, 0.0) / t)

    def to_record(self) -> dict:
        """Plain, JSON-ready form for ``market.vol_surfaces.params`` (see ``surface.store``).

        Per-expiry SVI params live under ``slices[i].params``. An ``ssvi``
        surface has them as null and adds a top-level ``ssvi`` object with the
        global parameters and ATM total variances.
        """
        rec = {
            "model": self.model,
            "reasons": list(self.reasons),
            "k_range": list(self.k_range),
            "slices": [
                {
                    "expiry_years": s.expiry_years,
                    "forward": s.forward,
                    "strikes_used": list(s.strikes),
                    "fit_rmse": s.fit_rmse,
                    "params": None
                    if s.params is None
                    else {
                        "a": s.params.a,
                        "b": s.params.b,
                        "rho": s.params.rho,
                        "m": s.params.m,
                        "sigma": s.params.sigma,
                    },
                    "reasons": list(s.reasons),
                    # The fitted points, so a surface that fell back to raw_interp can
                    # still be read at any log-moneyness (linear in k, no extrapolation).
                    "log_moneyness": list(s.log_moneyness),
                    "total_variance": list(s.total_variance),
                }
                for s in self.slices
            ],
        }
        if self.ssvi is not None:
            rec["ssvi"] = self.ssvi.to_record()
        return rec


def _calendar_violation(s1: ExpirySlice, s2: ExpirySlice, k_grid: np.ndarray) -> str | None:
    if s1.params is None or s2.params is None:
        return None
    w1 = s1.params.total_variance(k_grid)
    w2 = s2.params.total_variance(k_grid)
    if np.min(w2 - w1) < -ARBITRAGE_TOLERANCE:
        return (
            f"calendar arbitrage between {s1.expiry_years:g}y and {s2.expiry_years:g}y "
            "(total variance falls with time)"
        )
    return None


@dataclass(frozen=True)
class PreparedSlice:
    """One expiry after validation: sorted by log-moneyness, with its total variance."""

    expiry_years: float
    forward: float
    strikes: np.ndarray
    k: np.ndarray
    w: np.ndarray


def prepare_slices(slices: Sequence[SliceInput]) -> list[PreparedSlice]:
    """Validate the input and return the slices ordered by expiry, each sorted by k.

    Raises ``ValueError`` for an empty input, a duplicate expiry, a non-positive expiry or forward,
    or mismatched strike and vol lengths.
    """
    if not slices:
        raise ValueError("no expiries given")
    ordered = sorted(slices, key=lambda s: s.expiry_years)
    if len({s.expiry_years for s in ordered}) != len(ordered):
        raise ValueError("duplicate expiry")
    out: list[PreparedSlice] = []
    for s in ordered:
        if s.expiry_years <= 0 or s.forward <= 0:
            raise ValueError("expiry and forward must be positive")
        if len(s.strikes) != len(s.ivs):
            raise ValueError("strikes and ivs differ in length")
        k = np.array([math.log(K / s.forward) for K in s.strikes], dtype=float)
        w = np.array([iv * iv * s.expiry_years for iv in s.ivs], dtype=float)
        order = np.argsort(k)
        out.append(
            PreparedSlice(
                expiry_years=s.expiry_years,
                forward=s.forward,
                strikes=np.asarray(s.strikes, dtype=float)[order],
                k=k[order],
                w=w[order],
            )
        )
    return out


def raw_slice(
    p: PreparedSlice, params: SVIParams | None, fit_rmse: float | None, reasons: tuple[str, ...]
) -> ExpirySlice:
    return ExpirySlice(
        expiry_years=p.expiry_years,
        forward=p.forward,
        strikes=tuple(float(x) for x in p.strikes),
        log_moneyness=tuple(float(x) for x in p.k),
        total_variance=tuple(float(x) for x in p.w),
        params=params,
        fit_rmse=fit_rmse,
        reasons=reasons,
    )


def k_check_grid(prepared: Sequence[PreparedSlice]) -> np.ndarray:
    k_lo = min(float(p.k[0]) for p in prepared)
    k_hi = max(float(p.k[-1]) for p in prepared)
    return np.linspace(k_lo, k_hi, CHECK_GRID_POINTS)


def fit_surface(slices: Sequence[SliceInput]) -> VolSurface:
    """Fit SVI per expiry, run the arbitrage checks, and fall back to raw_interp on any failure.

    Never raises for bad market data: a slice that cannot be fitted is recorded with its reason
    and the surface is labelled raw_interp. Raises ``ValueError`` only for an empty input or a
    malformed slice (non-positive expiry or forward, mismatched lengths).
    """
    prepared = prepare_slices(slices)
    built: list[ExpirySlice] = []
    reasons: list[str] = []
    for p in prepared:
        slice_reasons: list[str] = []
        params: SVIParams | None = None
        rmse: float | None = None
        try:
            params, rmse = fit_svi_slice(p.k, p.w)
            if rmse > MAX_FIT_RMSE:
                slice_reasons.append(f"SVI fit RMSE {rmse:.2e} above {MAX_FIT_RMSE:.0e}")
                params = None
        except ValueError as exc:
            slice_reasons.append(f"SVI fit failed: {exc}")
        built.append(raw_slice(p, params, rmse, tuple(slice_reasons)))
        reasons.extend(f"T={p.expiry_years:g}: {r}" for r in slice_reasons)

    k_grid = k_check_grid(prepared)
    for s in built:
        if s.params is not None:
            why = butterfly_violation(s.params, k_grid)
            if why:
                reasons.append(f"T={s.expiry_years:g}: {why}")
    for s1, s2 in zip(built, built[1:], strict=False):
        why = _calendar_violation(s1, s2, k_grid)
        if why:
            reasons.append(why)

    model: Model = "raw_interp" if reasons else "svi"
    k_lo, k_hi = float(k_grid[0]), float(k_grid[-1])
    return VolSurface(
        model=model, slices=tuple(built), reasons=tuple(reasons), k_range=(k_lo, k_hi)
    )
