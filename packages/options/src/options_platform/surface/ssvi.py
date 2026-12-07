"""Global SSVI surface fit with arbitrage checks and raw-interp fallback (#108, D19a.2).

Gatheral and Jacquier (2014) surface parametrisation, in log-forward-moneyness k and with the
ATM total variance theta_i of each expiry as a free parameter:

    w(k, theta) = theta/2 * (1 + rho * phi(theta) * k + sqrt((phi(theta) * k + rho)^2 + 1 - rho^2))
    phi(theta)  = eta / (theta^gamma * (1 + theta)^(1 - gamma))

Global parameters: rho, eta, gamma. Per expiry: theta. One joint least-squares fit covers all
expiries. The fit passes only when every check on the observed k range holds:
- fit: RMSE in total variance per slice at most ``MAX_FIT_RMSE``;
- butterfly: density positivity g(k) >= 0 and w >= 0 on the grid, per slice;
- calendar: theta strictly increasing across expiries, and w(k, T2) >= w(k, T1) on the grid.

Any failure returns the same ``VolSurface`` with model ``raw_interp`` and the reasons attached.
Floats throughout: analytics output, not an authoritative price.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares

from options_platform.surface.svi import (
    ARBITRAGE_TOLERANCE,
    MAX_FIT_RMSE,
    SliceInput,
    VolSurface,
    k_check_grid,
    prepare_slices,
    raw_slice,
)

# Bounds on the global parameters and on each theta. rho is kept off the boundary.
_RHO_MAX = 0.999
_ETA_BOUNDS = (1e-6, 10.0)
_GAMMA_BOUNDS = (0.0, 1.0)
_THETA_BOUNDS = (1e-10, 20.0)


def ssvi_phi(theta, eta: float, gamma: float):
    theta = np.asarray(theta, dtype=float)
    return eta / (theta**gamma * (1.0 + theta) ** (1.0 - gamma))


def ssvi_total_variance(k, theta: float, rho: float, eta: float, gamma: float):
    k = np.asarray(k, dtype=float)
    phi = float(ssvi_phi(theta, eta, gamma))
    return 0.5 * theta * (1.0 + rho * phi * k + np.sqrt((phi * k + rho) ** 2 + 1.0 - rho**2))


def _derivatives(k: np.ndarray, theta: float, rho: float, eta: float, gamma: float):
    phi = float(ssvi_phi(theta, eta, gamma))
    root = np.sqrt((phi * k + rho) ** 2 + 1.0 - rho**2)
    w = 0.5 * theta * (1.0 + rho * phi * k + root)
    w1 = 0.5 * theta * phi * (rho + (phi * k + rho) / root)
    w2 = 0.5 * theta * phi**2 * (1.0 - rho**2) / root**3
    return w, w1, w2


def ssvi_butterfly_g(k: np.ndarray, theta: float, rho: float, eta: float, gamma: float):
    """Gatheral-Jacquier density function g(k). g >= 0 everywhere means no butterfly."""
    w, w1, w2 = _derivatives(k, theta, rho, eta, gamma)
    return (1 - k * w1 / (2 * w)) ** 2 - (w1**2 / 4) * (1 / w + 0.25) + w2 / 2


@dataclass(frozen=True)
class SSVIFit:
    rho: float
    eta: float
    gamma: float
    # ATM total variance per expiry, in the same order as the surface's slices.
    thetas: tuple[float, ...]

    def slice_total_variance(self, idx: int, k):
        return ssvi_total_variance(k, self.thetas[idx], self.rho, self.eta, self.gamma)

    def to_record(self) -> dict:
        return {
            "rho": self.rho,
            "eta": self.eta,
            "gamma": self.gamma,
            "atm_total_variance": list(self.thetas),
        }


def _residuals(x: np.ndarray, data: Sequence[tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
    rho, eta, gamma = x[0], x[1], x[2]
    out = []
    for i, (k, w) in enumerate(data):
        out.append(ssvi_total_variance(k, x[3 + i], rho, eta, gamma) - w)
    return np.concatenate(out)


def _starts(data: Sequence[tuple[np.ndarray, np.ndarray]]) -> list[np.ndarray]:
    theta0 = [max(float(np.interp(0.0, k, w)), 1e-6) for k, w in data]
    starts = []
    for rho0 in (-0.5, 0.0):
        for gamma0 in (0.3, 0.6):
            starts.append(np.array([rho0, 1.0, gamma0, *theta0]))
    return starts


def fit_ssvi(data: Sequence[tuple[np.ndarray, np.ndarray]]) -> tuple[SSVIFit, list[float]]:
    """Joint SSVI fit to (k, w) per expiry, ordered by expiry. Returns (fit, RMSE per slice)."""
    n = len(data)
    lo = np.array([-_RHO_MAX, _ETA_BOUNDS[0], _GAMMA_BOUNDS[0]] + [_THETA_BOUNDS[0]] * n)
    hi = np.array([_RHO_MAX, _ETA_BOUNDS[1], _GAMMA_BOUNDS[1]] + [_THETA_BOUNDS[1]] * n)
    best = None
    for x0 in _starts(data):
        x0 = np.clip(x0, lo + 1e-9, hi - 1e-9)
        res = least_squares(
            _residuals, x0, args=(data,), bounds=(lo, hi), xtol=1e-12, ftol=1e-12, gtol=1e-12
        )
        if best is None or res.cost < best.cost:
            best = res
    x = best.x
    rmses = []
    for i, (k, w) in enumerate(data):
        r = ssvi_total_variance(k, x[3 + i], x[0], x[1], x[2]) - w
        rmses.append(float(math.sqrt(np.mean(r**2))))
    fit = SSVIFit(
        rho=float(x[0]),
        eta=float(x[1]),
        gamma=float(x[2]),
        thetas=tuple(float(v) for v in x[3:]),
    )
    return fit, rmses


def fit_ssvi_surface(slices: Sequence[SliceInput]) -> VolSurface:
    """Fit the global SSVI surface and run its checks. Falls back to raw_interp on any failure.

    Raises ``ValueError`` only for malformed input, as ``svi.fit_surface`` does.
    """
    prepared = prepare_slices(slices)
    data = [(p.k, p.w) for p in prepared]
    reasons: list[str] = []
    fit_rmse: list[float | None] = [None] * len(prepared)
    fit: SSVIFit | None = None
    try:
        fit, rmses = fit_ssvi(data)
    except (ValueError, np.linalg.LinAlgError) as exc:
        reasons.append(f"SSVI fit failed: {exc}")
    else:
        for i, (p, r) in enumerate(zip(prepared, rmses, strict=True)):
            fit_rmse[i] = r
            if r > MAX_FIT_RMSE:
                reasons.append(
                    f"T={p.expiry_years:g}: SSVI fit RMSE {r:.2e} above {MAX_FIT_RMSE:.0e}"
                )

    if fit is not None and not reasons:
        reasons.extend(_arbitrage_reasons(prepared, fit))

    model = "raw_interp" if reasons or fit is None else "ssvi"
    slices = []
    for i, p in enumerate(prepared):
        slice_reasons = tuple(r for r in reasons if r.startswith(f"T={p.expiry_years:g}:"))
        slices.append(raw_slice(p, None, fit_rmse[i], slice_reasons))
    k_grid = k_check_grid(prepared)
    return VolSurface(
        model=model,
        slices=tuple(slices),
        reasons=tuple(reasons),
        k_range=(float(k_grid[0]), float(k_grid[-1])),
        ssvi=fit if model == "ssvi" else None,
    )


def _arbitrage_reasons(prepared, fit: SSVIFit) -> list[str]:
    reasons: list[str] = []
    thetas = fit.thetas
    if any(b <= a for a, b in zip(thetas, thetas[1:], strict=False)):
        reasons.append("calendar arbitrage: ATM total variance does not increase with expiry")
    k_grid = k_check_grid(prepared)
    for i, p in enumerate(prepared):
        w, _, _ = _derivatives(k_grid, thetas[i], fit.rho, fit.eta, fit.gamma)
        if np.min(w) <= 0:
            reasons.append(f"T={p.expiry_years:g}: negative total variance")
            continue
        g = ssvi_butterfly_g(k_grid, thetas[i], fit.rho, fit.eta, fit.gamma)
        if np.min(g) < -ARBITRAGE_TOLERANCE:
            reasons.append(f"T={p.expiry_years:g}: butterfly arbitrage (density negative)")
    for i in range(len(prepared) - 1):
        w1 = fit.slice_total_variance(i, k_grid)
        w2 = fit.slice_total_variance(i + 1, k_grid)
        if np.min(w2 - w1) < -ARBITRAGE_TOLERANCE:
            reasons.append(
                f"calendar arbitrage between {prepared[i].expiry_years:g}y and "
                f"{prepared[i + 1].expiry_years:g}y (total variance falls with time)"
            )
    return reasons
