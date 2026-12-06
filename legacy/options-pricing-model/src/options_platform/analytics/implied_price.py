"""What the option prices say about the share price on expiry.

Reads the Breeden-Litzenberger density from a SmileResult and turns it into a
distribution of the share price at expiry. The distribution is risk-neutral: it
reflects what the quoted prices imply, including risk premia and hedging demand,
so it is a read of the market, not a forecast.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from options_platform.analytics.smile import SmileResult
from options_platform.analytics.smile_density import fitted_density

PERCENTILES = (5, 10, 25, 50, 75, 90, 95)
FORWARD_TOL = 0.01  # flag when the density mean is more than 1% away from the forward
THIN_FIT = 6  # flag a smile fitted from fewer usable strikes than this
WING_MAX = 0.25  # flag when more than this share of mass is extrapolated
COVERAGE_MIN = 0.95  # flag when less than 95% of the mass sits between the quoted strikes


@dataclass(frozen=True)
class ImpliedPrice:
    spot: float
    forward: float
    mean: float
    median: float
    mode: float
    percentiles: dict[int, float]
    prob_above_spot: float | None  # None when spot lies outside the quoted strikes
    prob_below_spot: float | None
    coverage: float  # share of the risk-neutral mass between the quoted strikes
    method: str  # "fitted smile" or "raw call mids"
    notes: tuple[str, ...]


def implied_price(
    result: SmileResult, percentiles: tuple[int, ...] = PERCENTILES
) -> ImpliedPrice | None:
    """Distribution of the share price at expiry implied by the option density.

    Returns None when the result has no usable density (fewer than three call mids).
    """
    notes: list[str] = []
    fitted = fitted_density(result)
    if fitted is not None:
        K = np.array(fitted.strikes)
        pdf = np.array(fitted.density)
        coverage = fitted.quoted_mass
        method = "fitted smile"
        if fitted.points_used < THIN_FIT:
            notes.append(
                f"smile fitted from only {fitted.points_used} usable strikes; "
                f"treat the shape as rough (fit error {fitted.fit_rmse:.1%} vol)"
            )
        if fitted.wing_mass > WING_MAX:
            notes.append(
                f"{fitted.wing_mass:.0%} of the mass lies outside the quoted strikes "
                f"({fitted.quoted_low:g} to {fitted.quoted_high:g}) and comes from flat-vol "
                "extrapolation"
            )
    else:
        if len(result.density) < 3:
            return None
        K = np.array([k for k, _ in result.density])
        dens = np.array([d for _, d in result.density])
        pos = np.clip(dens, 0.0, None)
        total = float(np.trapezoid(pos, K))
        if total <= 0:
            return None
        pdf = pos / total
        coverage = total  # a complete density integrates to 1 over all strikes
        method = "raw call mids"
        notes.append("too few usable smile points to fit; used the raw call-mid density")
        if coverage < COVERAGE_MIN:
            notes.append(
                f"only {coverage:.0%} of the risk-neutral mass lies between the quoted strikes; "
                "the tails are cut off"
            )
        neg = result.summary.density_negative_share
        if neg:
            notes.append(f"{neg:.0%} of the density is negative (noisy quotes); set to zero")

    cdf = np.concatenate(([0.0], np.cumsum((pdf[1:] + pdf[:-1]) / 2 * np.diff(K))))
    cdf = cdf / cdf[-1]

    mean = float(np.trapezoid(K * pdf, K))
    forward = result.summary.forward
    if abs(mean / forward - 1) > FORWARD_TOL:
        notes.append(
            f"density mean {mean:.2f} is {mean / forward - 1:+.1%} from the forward; "
            "check the wings"
        )

    spot = result.chain.spot
    inside = K[0] <= spot <= K[-1]
    below = float(np.interp(spot, K, cdf)) if inside else None
    if fitted is not None and not fitted.quoted_low <= spot <= fitted.quoted_high:
        notes.append(
            "spot lies outside the quoted strikes; the probability against it is extrapolated"
        )
    elif not inside:
        notes.append(
            "spot lies outside the quoted strikes, so probabilities against spot are unavailable"
        )

    return ImpliedPrice(
        spot=spot,
        forward=forward,
        mean=mean,
        median=float(np.interp(0.5, cdf, K)),
        mode=float(K[np.argmax(pdf)]),
        percentiles={p: float(np.interp(p / 100, cdf, K)) for p in percentiles},
        prob_above_spot=None if below is None else 1.0 - below,
        prob_below_spot=below,
        coverage=coverage,
        method=method,
        notes=tuple(notes),
    )


def render_implied_price(ip: ImpliedPrice | None) -> str:
    """Plain-text summary of the implied share price."""
    if ip is None:
        return "Implied share price: not available (needs at least three call mids)."
    lines = [
        f"Implied share price at expiry (risk-neutral, {ip.method}), "
        f"spot {ip.spot:.2f}, forward {ip.forward:.2f}",
        f"  median {ip.median:.2f} ({_pct_move(ip.median, ip.spot)}), "
        f"mean {ip.mean:.2f}, peak {ip.mode:.2f}",
        "  percentiles: " + ", ".join(f"{p}th {v:.2f}" for p, v in ip.percentiles.items()),
    ]
    if ip.prob_above_spot is not None and ip.prob_below_spot is not None:
        lines.append(
            f"  chance of finishing above spot {ip.prob_above_spot:.1%}, "
            f"below spot {ip.prob_below_spot:.1%}"
        )
    lines.append(f"  mass inside quoted strikes {ip.coverage:.0%}")
    lines.extend(f"  note: {note}" for note in ip.notes)
    return "\n".join(lines)


def _pct_move(price: float, spot: float) -> str:
    return f"{price / spot - 1:+.1%}"
