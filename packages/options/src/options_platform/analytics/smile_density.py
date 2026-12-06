"""Risk-neutral density from a fitted smile (issue #46).

The raw second difference of call mids needs three adjacent surviving strikes and goes
negative on noisy quotes, so it cuts off wherever quotes are filtered. This builds the
density from a smooth fit of the usable OTM vols instead: total variance is fitted as a
quadratic in log-moneyness, held flat in vol outside the quoted strikes, priced with
Black-76 on a fine strike grid, and differentiated twice (Breeden-Litzenberger).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.stats import norm

from options_platform.analytics.smile import SmileResult

MIN_POINTS = 4  # usable smile points needed for a quadratic fit with a residual check
GRID_POINTS = 4001
SD_SPAN = 6.0  # grid half-width in standard deviations of log price


@dataclass(frozen=True)
class FittedDensity:
    strikes: tuple[float, ...]
    density: tuple[float, ...]  # per dollar, integrates to 1
    quoted_low: float
    quoted_high: float
    quoted_mass: float  # share of mass between the lowest and highest usable strike
    wing_mass: float  # share outside them (extrapolated, flat vol)
    negative_share: float  # negative mass before clipping, as a share of positive mass
    fit_rmse: float  # RMSE of the fitted vols against the usable vols, annualised decimal
    points_used: int


def fitted_density(result: SmileResult) -> FittedDensity | None:
    """Density of the share price at expiry from the fitted smile; None if too few points."""
    pts = [(r.strike, r.smile_vol) for r in result.rows if r.usable and r.smile_vol]
    if len(pts) < MIN_POINTS:
        return None
    F, T = result.summary.forward, result.summary.t_years
    r = result.chain.rate
    K_obs = np.array([p[0] for p in pts])
    v_obs = np.array([p[1] for p in pts])
    x_obs = np.log(K_obs / F)
    w_obs = v_obs**2 * T
    coef = np.polyfit(x_obs, w_obs, 2)
    w_floor = 0.25 * float(w_obs.min())

    def vol_at(K: np.ndarray) -> np.ndarray:
        x = np.clip(np.log(K / F), x_obs.min(), x_obs.max())  # flat vol beyond the quotes
        return np.sqrt(np.maximum(np.polyval(coef, x), w_floor) / T)

    sigma_t = float(v_obs.max()) * math.sqrt(T)
    lo = min(F * math.exp(-SD_SPAN * sigma_t), 0.8 * float(K_obs.min()))
    hi = max(F * math.exp(SD_SPAN * sigma_t), 1.2 * float(K_obs.max()))
    K = np.linspace(lo, hi, GRID_POINTS)
    vol = vol_at(K)
    sd = vol * math.sqrt(T)
    d1 = (np.log(F / K) + 0.5 * sd**2) / sd
    C = math.exp(-r * T) * (F * norm.cdf(d1) - K * norm.cdf(d1 - sd))
    h = K[1] - K[0]
    dens = math.exp(r * T) * (C[2:] - 2 * C[1:-1] + C[:-2]) / h**2
    Kc = K[1:-1]
    pos = np.clip(dens, 0.0, None)
    neg = float(np.trapezoid(np.clip(-dens, 0.0, None), Kc))
    total = float(np.trapezoid(pos, Kc))
    if total <= 0:
        return None
    pdf = pos / total
    cdf = np.concatenate(([0.0], np.cumsum((pdf[1:] + pdf[:-1]) / 2 * np.diff(Kc))))
    cdf /= cdf[-1]
    qlo, qhi = float(K_obs.min()), float(K_obs.max())
    inside = float(np.interp(qhi, Kc, cdf) - np.interp(qlo, Kc, cdf))
    fit = np.sqrt(np.maximum(np.polyval(coef, x_obs), w_floor) / T)
    return FittedDensity(
        strikes=tuple(float(k) for k in Kc),
        density=tuple(float(d) for d in pdf),
        quoted_low=qlo,
        quoted_high=qhi,
        quoted_mass=inside,
        wing_mass=1.0 - inside,
        negative_share=neg / total,
        fit_rmse=float(np.sqrt(np.mean((fit - v_obs) ** 2))),
        points_used=len(pts),
    )
