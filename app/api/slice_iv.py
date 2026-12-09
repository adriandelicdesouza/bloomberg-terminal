"""Read an implied vol off one stored surface slice.

The slice is ``vol_surfaces.params['slices'][i]``.

A slice holds raw SVI parameters when the fit passed its checks, otherwise the fitted
points (``log_moneyness`` and ``total_variance``) of a raw_interp surface. ``k`` is
log-forward-moneyness ln(K / F) and ``t`` the slice's years to expiry.
"""

from __future__ import annotations

import math
from typing import Any


def slice_iv(sl: dict[str, Any], k: float, t: float) -> float | None:
    """IV at log-moneyness ``k``, or None when the slice cannot give a positive one.

    SVI is evaluated anywhere. The point set is read linearly inside its quoted
    range and is never extrapolated.
    """
    if t <= 0:
        return None
    p = sl.get("params")
    if p is not None:
        w = p["a"] + p["b"] * (
            p["rho"] * (k - p["m"]) + math.sqrt((k - p["m"]) ** 2 + p["sigma"] ** 2)
        )
        return math.sqrt(w / t) if w > 0 else None
    ks, ws = sl.get("log_moneyness"), sl.get("total_variance")
    if not ks or not ws or k < ks[0] or k > ks[-1]:
        return None
    for i in range(1, len(ks)):
        if k <= ks[i]:
            span = ks[i] - ks[i - 1]
            lam = 0.0 if span == 0 else (k - ks[i - 1]) / span
            w = (1 - lam) * ws[i - 1] + lam * ws[i]
            return math.sqrt(w / t) if w > 0 else None
    return None


def nearest_slice(
    slices: list[dict[str, Any]], years: float, tol: float = 0.003
) -> dict[str, Any] | None:
    """The stored slice whose expiry is within ``tol`` years of ``years``."""
    best = min(
        slices, key=lambda s: abs(float(s["expiry_years"]) - years), default=None
    )
    if best is None or abs(float(best["expiry_years"]) - years) > tol:
        return None
    return best
