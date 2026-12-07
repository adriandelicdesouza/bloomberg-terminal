"""Dupire local vol from an arbitrage-free SVI surface (#109, D19a.5/D19a.6).

With total variance w(k, T) in forward log-moneyness k, Gatheral's form of Dupire is

    sigma_loc^2 = (dw/dT) / (1 - (k / w) dw/dk + 1/4 (-1/4 - 1/w + k^2/w^2) (dw/dk)^2 + 1/2 d2w/dk2)

Local vol is refused unless the surface passed every check (``VolSurface.passed``), and refused
in the extrapolated region beyond the last listed expiry, where dw/dT is zero by construction.
"""

from __future__ import annotations

import math

from options_platform.surface.svi import VolSurface


def local_vol(surface: VolSurface, k: float, expiry_years: float) -> float:
    """Local vol at log-forward-moneyness ``k`` and time ``expiry_years``.

    Raises ``ValueError`` when the surface failed its checks, the point is outside the listed
    expiries, or the Dupire denominator is not positive (no local vol at that point).
    """
    if not surface.passed:
        raise ValueError("local vol refused: the surface failed its arbitrage checks (raw_interp)")
    ts = surface.expiries
    if not (ts[0] <= expiry_years < ts[-1]):
        raise ValueError("local vol is only computed between the first and last listed expiry")

    w = float(surface.total_variance_at(k, expiry_years))
    w_k, w_kk = _k_derivatives(surface, k, expiry_years)
    dt = 1e-6 * max(1.0, ts[-1])
    t_hi = min(expiry_years + dt, ts[-1] - 1e-12)
    t_lo = max(expiry_years - dt, ts[0])
    w_t = (
        float(surface.total_variance_at(k, t_hi)) - float(surface.total_variance_at(k, t_lo))
    ) / (t_hi - t_lo)

    denom = (
        1.0 - (k / w) * w_k + 0.25 * (-0.25 - 1.0 / w + k * k / (w * w)) * w_k * w_k + 0.5 * w_kk
    )
    if denom <= 0 or w_t <= 0:
        raise ValueError("no local vol at this point (Dupire denominator or dw/dT not positive)")
    return math.sqrt(w_t / denom)


def _k_derivatives(surface: VolSurface, k: float, t: float) -> tuple[float, float]:
    """dw/dk and d2w/dk2 at (k, t). Linear in T between expiries, so the blend is exact."""
    ts = surface.expiries
    if t >= ts[-1]:
        idx_pairs = [(len(ts) - 1, 1.0)]
    elif t <= ts[0]:
        idx_pairs = [(0, t / ts[0])]
    else:
        j = max(i for i in range(len(ts) - 1) if ts[i] <= t)
        lam = (t - ts[j]) / (ts[j + 1] - ts[j])
        idx_pairs = [(j, 1 - lam), (j + 1, lam)]
    d1 = d2 = 0.0
    for idx, weight in idx_pairs:
        p = surface.slices[idx].params
        if p is None:
            raise ValueError("local vol refused: missing SVI parameters")
        d1 += weight * float(p.w_k(k))
        d2 += weight * float(p.w_kk(k))
    return d1, d2
