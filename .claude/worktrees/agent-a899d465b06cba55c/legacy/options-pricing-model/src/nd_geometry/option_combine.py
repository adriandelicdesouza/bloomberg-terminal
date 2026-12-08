"""Option-implied price density, combined with the DCF belief density.

Two densities over the same stock:
  - the option market's risk-neutral density of the price at expiry, recovered from a single-expiry
    chain by
    Breeden-Litzenberger (e^{rT} d2C/dK2) on a smooth implied-vol fit across strikes;
  - the DCF belief density of today's fair value per share, from the belief draws.

To put both on one scale, the option density is brought back to today by the risk-neutral forward
factor e^{(r-q)T}: x_today = S_T * e^{-(r-q)T}. That mapping is an assumption (it treats the option
market's price at
expiry as a spot-equivalent value today); the report says so.

The combined density is the normalised product p_dcf(x) * p_opt(x): mass is high only where both
agree. A mixture (0.5 p_dcf + 0.5 p_opt) is reported alongside, since a product becomes empty when
the two do not overlap.

Estimands (what a probability computed here refers to):
  - p_opt (option density, and any probability read from it): RISK-NEUTRAL. It is implied by option
    prices under the risk-neutral measure, with the forward set by r and q. It is not a forecast of
    how often the price will
    land in a range. It is not real-world probability.
  - p_dcf (DCF belief density): a subjective belief about fair value, built from the DCF inputs and
    their ranges. It is real-world only in the sense that it is the analyst's belief; it is not
    option-implied and not
    calibrated out of sample (see issue #8).
  - product and mixture: NO DEFINED ESTIMAND. The product multiplies a risk-neutral density by a
    subjective belief, and the mixture averages the two. Their values are heuristic agreement
    scores, not probabilities of an outcome under either measure.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
from scipy.stats import gaussian_kde

from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price
from options_platform.pricing.implied_vol import solve_implied_vol

CALL, PUT = "call", "put"

# Diagnostics tolerances for the option density (issues #1 and #2). A result outside a tolerance is
# still returned, but carries a warning, so the caller can label it rather than present it as data.
MASS_TOLERANCE = 0.01  # |raw integral - 1| of e^{rT} d2C/dK2 before normalising
NEGATIVE_SHARE_TOLERANCE = 0.005  # negative mass as a share of the positive mass
MEAN_FORWARD_TOLERANCE = 0.01  # |mean of the normalised density / forward - 1|
EXTRAPOLATION_TOLERANCE = (
    0.05  # normalised mass outside the usable quoted strikes, both wings together
)
# Wing cap (issue #2). Each wing (below the lowest usable strike, above the highest) may carry at
# most this normalised mass in the fitted extrapolation. Within the cap the extrapolated mass is
# kept and reported. Above it, the density is cut back to the quoted strikes on that wing (no
# extrapolation beyond them), the density is renormalised, and the removed mass is reported as
# `mass_removed_by_cap`. 5% is applied per wing (so up to 10% in total before the 5% total
# warning is exceeded in both wings); docs/METHODOLOGY.md section 1 states this (#31).
WING_MASS_CAP = 0.05
# Overlap of the two densities (issue #13), measured by the scale-free coefficient
#   integral(p q) / sqrt(integral(p^2) integral(q^2)),
#   which is 1 for identical densities and 0 for disjoint ones. The raw integral of p q scales
#   with 1 / spread, so it cannot carry a fixed threshold. For two normal densities with the same
#   spread s the coefficient is exp(-d^2 / 4 s^2), where d is the gap between the means, so 0.10
#   corresponds to a gap of about 3.0 spreads and 0.01 to about 4.3. Below OVERLAP_REFUSE the
#   product is not normalised, because dividing by a near-zero mass amplifies noise. Below
#   OVERLAP_WARN it is normalised and flagged.
OVERLAP_REFUSE = 0.01
OVERLAP_WARN = 0.10


def _bsm_call(spot, strike, t, rate, vol, q):
    """Black-Scholes call price, from options_platform.pricing.bsm (the single BSM
    implementation)."""
    return bsm_price(spot, strike, t, rate, vol, OptionType.CALL, q)


def implied_vol_call(
    price: float, spot: float, strike: float, t: float, rate: float, q: float = 0.0
):
    """Black-Scholes implied vol of a call, from options_platform.pricing.implied_vol (the single IV
    solver).

    None if the price is outside the no-arbitrage bounds, or if the shared solver rejects the root
    (vol not
    identified, or residual too large); the caller treats None as "no usable quote".
    """
    lower = max(spot * math.exp(-q * t) - strike * math.exp(-rate * t), 0.0)
    if not (lower + 1e-10 < price < spot * math.exp(-q * t)):
        return None
    try:
        return solve_implied_vol(price, lambda vol: _bsm_call(spot, strike, t, rate, vol, q))
    except ValueError:
        return None


def otm_call_quotes(quotes, spot: float, rate: float, t: float, q: float = 0.0):
    """Out-of-the-money quotes as call prices: calls at or above spot, puts below spot converted by
    put-call parity.

    quotes: iterable of (strike, option_type, mid_price), option_type 'call' or 'put'.
    Returns strikes and call prices, sorted by strike, with quotes that fail basic checks dropped.
    """
    rows = {}
    for strike, kind, mid in quotes:
        if mid is None or not np.isfinite(mid) or mid <= 0 or strike <= 0:
            continue
        if kind == CALL and strike >= spot:
            call = float(mid)
        elif kind == PUT and strike < spot:
            call = float(mid) + spot * math.exp(-q * t) - strike * math.exp(-rate * t)
        else:
            continue
        rows[float(strike)] = call
    strikes = np.array(sorted(rows))
    return strikes, np.array([rows[k] for k in strikes])


@dataclass(frozen=True)
class OptionDensity:
    """Risk-neutral density of the price at expiry. Estimand: RISK-NEUTRAL (implied by option
    prices), not a real-world frequency or forecast. Probabilities read from `density`, `cdf` or
    `quantiles` inherit that estimand."""

    grid: np.ndarray  # price at expiry
    density: np.ndarray  # integrates to 1 over grid
    forward: float  # spot * e^{(r-q)T}
    rate: float
    q: float
    t: float
    fit_rmse_vol: (
        float  # RMS error of the smooth smile against the quoted implied vols (in vol points)
    )
    points: int  # strikes used
    # integral of e^{rT} d2C/dK2 over the grid, signed, before any clipping or normalising
    raw_mass: float
    negative_mass_share: float  # negative part of that integral, as a share of its positive part
    mean_forward_error: float  # mean of the returned density divided by the forward, minus 1
    mass_below_quotes: float  # normalised probability below the lowest usable quoted strike
    mass_above_quotes: float  # normalised probability above the highest usable quoted strike
    warnings: tuple[str, ...] = ()  # empty when every diagnostic is inside its tolerance
    # Issue #1 (FLAG approach). valid is False when the raw mass is outside MASS_TOLERANCE or the
    # negative share exceeds NEGATIVE_SHARE_TOLERANCE. An invalid smile is still returned, so
    # callers
    # can show it, but
    # `density` is then not a probability density and must not be presented as one.
    valid: bool = True
    invalid_reasons: tuple[str, ...] = ()  # empty when valid
    raw_density: np.ndarray | None = (
        None  # signed e^{rT} d2C/dK2 on grid, before clipping or normalising
    )
    # True when any grid point was negative and was set to zero in `density`. Set whether or not the
    # smile is
    # valid, so the clipping is never hidden, including the small clipping inside the tolerance.
    clipped: bool = False
    # Issue #2 (wing cap). mass_outside_quotes is the total of mass_below_quotes and
    # mass_above_quotes, both measured before the cap. capped_wings names the wings ('lower',
    # 'upper') whose mass exceeded WING_MASS_CAP; on those wings `density` is zero beyond the quoted
    # strikes, and mass_removed_by_cap is the share of the pre-cap normalised mass that was removed.
    # All three are empty or zero when no wing exceeds the cap.
    mass_outside_quotes: float = 0.0
    capped_wings: tuple[str, ...] = ()
    mass_removed_by_cap: float = 0.0

    def mean(self) -> float:
        return float(np.trapezoid(self.grid * self.density, self.grid))

    def cdf(self) -> np.ndarray:
        c = np.concatenate(
            [[0.0], np.cumsum(0.5 * (self.density[1:] + self.density[:-1]) * np.diff(self.grid))]
        )
        return c / c[-1]

    def quantiles(self, probs=(0.05, 0.5, 0.95)) -> dict[float, float]:
        c = self.cdf()
        return {p: float(np.interp(p, c, self.grid)) for p in probs}

    def prob_above(self, level: float) -> float:
        c = self.cdf()
        return float(1 - np.interp(level, self.grid, c))


def option_density(
    strikes,
    call_prices,
    spot: float,
    rate: float,
    t: float,
    q: float = 0.0,
    degree: int = 2,
    grid_points: int = 2000,
) -> OptionDensity:
    """Risk-neutral density of the price at expiry from call prices across strikes."""
    strikes = np.asarray(strikes, dtype=float)
    call_prices = np.asarray(call_prices, dtype=float)
    if t <= 0:
        raise ValueError("expiry must be in the future")
    forward = spot * math.exp((rate - q) * t)
    ivs = []
    keep = []
    for k, c in zip(strikes, call_prices, strict=False):
        iv = implied_vol_call(c, spot, k, t, rate, q)
        if iv is not None and 0.05 <= iv <= 2.5:
            ivs.append(iv)
            keep.append(k)
    if len(keep) < degree + 3:
        raise ValueError(
            f"need at least {degree + 3} usable strikes for a smile fit, got {len(keep)}"
        )
    keep = np.array(keep)
    ivs = np.array(ivs)
    x = np.log(keep / forward)
    coef = np.polyfit(x, ivs, degree)
    resid = np.polyval(coef, x) - ivs
    # one robust pass: drop quotes that sit more than 3 robust sd off the first fit, then refit
    scale = 1.4826 * np.median(np.abs(resid - np.median(resid))) + 1e-6
    good = np.abs(resid) <= 3 * scale
    if good.sum() >= degree + 3 and not good.all():
        keep, ivs, x = keep[good], ivs[good], x[good]
        coef = np.polyfit(x, ivs, degree)
        resid = np.polyval(coef, x) - ivs
    rmse = float(np.sqrt(np.mean(resid**2)))

    lo, hi = keep.min() * 0.5, keep.max() * 1.5
    lo = max(lo, 1e-3 * spot)
    grid = np.linspace(lo, hi, grid_points)
    fitted = np.clip(np.polyval(coef, np.log(grid / forward)), 0.01, 3.0)
    prices = np.array(
        [_bsm_call(spot, k, t, rate, v, q) for k, v in zip(grid, fitted, strict=False)]
    )
    second = np.gradient(np.gradient(prices, grid), grid)
    signed = math.exp(rate * t) * second

    # Record the raw integral before clipping. A density that integrates to 1 with no negative part
    # is consistent with no arbitrage; negative mass means the smile implies a call price rising in
    # strike.
    positive_total = float(np.trapezoid(np.clip(signed, 0.0, None), grid))
    negative_total = float(-np.trapezoid(np.clip(signed, None, 0.0), grid))
    raw_mass = positive_total - negative_total
    if positive_total <= 0:
        raise ValueError("the fitted smile gives no positive density")
    negative_share = negative_total / positive_total

    density = np.clip(signed, 0.0, None) / positive_total
    pre_cap = OptionDensity(
        grid, density, forward, rate, q, t, rmse, len(keep), raw_mass, negative_share, 0.0, 0.0, 0.0
    )
    cdf = pre_cap.cdf()
    below = float(np.interp(keep.min(), grid, cdf))
    above = float(1.0 - np.interp(keep.max(), grid, cdf))

    # Wing cap (issue #2): a wing over the cap is cut back to the quoted strikes, so nothing beyond
    # them is extrapolated on that wing. Wings within the cap are untouched, so valid inputs keep
    # their output.
    capped_wings = tuple(
        name for name, m in (("lower", below), ("upper", above)) if m > WING_MASS_CAP
    )
    removed = 0.0
    if capped_wings:
        kept = np.ones(grid.shape, dtype=bool)
        if "lower" in capped_wings:
            kept &= grid >= keep.min()
        if "upper" in capped_wings:
            kept &= grid <= keep.max()
        total_before = float(np.trapezoid(density, grid))
        density = np.where(kept, density, 0.0)
        total_after = float(np.trapezoid(density, grid))
        removed = 1.0 - total_after / total_before
        density = density / total_after

    result = OptionDensity(
        grid, density, forward, rate, q, t, rmse, len(keep), raw_mass, negative_share, 0.0, 0.0, 0.0
    )
    mean_error = result.mean() / forward - 1.0

    mass_bad = abs(raw_mass - 1.0) > MASS_TOLERANCE
    negative_bad = negative_share > NEGATIVE_SHARE_TOLERANCE
    reasons = []
    if mass_bad:
        reasons.append(f"raw mass {raw_mass:.4f} is off 1 by more than {MASS_TOLERANCE}")
    if negative_bad:
        reasons.append(
            f"negative mass is {negative_share:.2%} of positive mass, "
            f"above {NEGATIVE_SHARE_TOLERANCE:.2%}"
        )

    warnings = []
    if mass_bad:
        warnings.append(
            f"raw mass {raw_mass:.4f} is off 1 by more than {MASS_TOLERANCE}; the smile is not "
            "arbitrage-consistent and the normalised density is not a clean probability"
        )
    if negative_bad:
        warnings.append(
            f"negative mass is {negative_share:.2%} of positive mass and was clipped to zero"
        )
    if abs(mean_error) > MEAN_FORWARD_TOLERANCE:
        warnings.append(f"mean of the density is {mean_error:+.2%} from the forward")
    if below + above > EXTRAPOLATION_TOLERANCE:
        warnings.append(f"{below + above:.1%} of the probability lies outside the quoted strikes")
    for wing, m in (("lower", below), ("upper", above)):
        if wing in capped_wings:
            warnings.append(
                f"{m:.1%} of the probability lies beyond the quoted strikes on the {wing} wing, "
                f"above "
                f"the {WING_MASS_CAP:.0%} cap; that wing was cut back to the quoted strikes and "
                "its mass removed, not extrapolated"
            )

    return OptionDensity(
        grid,
        density,
        forward,
        rate,
        q,
        t,
        rmse,
        len(keep),
        raw_mass,
        negative_share,
        mean_error,
        below,
        above,
        tuple(warnings),
        valid=not reasons,
        invalid_reasons=tuple(reasons),
        raw_density=signed,
        clipped=bool(np.any(signed < 0)),
        mass_outside_quotes=below + above,
        capped_wings=capped_wings,
        mass_removed_by_cap=removed,
    )


@dataclass(frozen=True)
class Combined:
    """Combined view on one grid. Estimands:
    - `option` (and `summary(option)`): RISK-NEUTRAL, from option prices.
    - `dcf` (and `summary(dcf)`): subjective DCF belief, not option-implied and not calibrated.
    - `product` and `mixture` (and their summaries): NO DEFINED ESTIMAND. Heuristic agreement
      scores, not
      probabilities of an outcome under the risk-neutral or the real-world measure.
    """

    grid: np.ndarray  # fair value per share, today's scale
    dcf: np.ndarray
    option: np.ndarray
    product: np.ndarray | None  # normalised p_dcf * p_opt; None if the two densities do not overlap
    mixture: np.ndarray
    # integral of the unnormalised product: its scale depends on the spread of the densities
    overlap: float
    market_price: float
    overlap_warning: str | None = None  # set when the overlap coefficient is below OVERLAP_WARN
    overlap_coefficient: float = 0.0  # scale-free overlap in [0, 1]; the thresholds apply to this
    option_valid: bool = True  # False when the option density failed its validity checks (#29)

    def summary(self, density: np.ndarray | None) -> dict[str, float]:
        if density is None:
            return {}
        c = np.concatenate(
            [[0.0], np.cumsum(0.5 * (density[1:] + density[:-1]) * np.diff(self.grid))]
        )
        c = c / c[-1]
        return {
            "p5": float(np.interp(0.05, c, self.grid)),
            "p50": float(np.interp(0.5, c, self.grid)),
            "p95": float(np.interp(0.95, c, self.grid)),
            "p_above_market": float(1 - np.interp(self.market_price, self.grid, c)),
        }


def combine(dcf_draws, opt: OptionDensity, market_price: float, points: int = 1500) -> Combined:
    draws = np.asarray(dcf_draws, dtype=float)
    draws = draws[np.isfinite(draws)]
    factor = math.exp((opt.rate - opt.q) * opt.t)  # S_T -> today
    lo = min(np.percentile(draws, 0.1), opt.grid[0] / factor)
    hi = max(np.percentile(draws, 99.9), opt.grid[-1] / factor)
    x = np.linspace(max(lo, 1e-6), hi, points)
    dcf = gaussian_kde(draws)(x)
    option = np.interp(x * factor, opt.grid, opt.density, left=0.0, right=0.0) * factor
    dcf = dcf / np.trapezoid(dcf, x)
    option = option / np.trapezoid(option, x)
    raw = dcf * option
    overlap = float(np.trapezoid(raw, x))
    coefficient = overlap / math.sqrt(
        float(np.trapezoid(dcf**2, x)) * float(np.trapezoid(option**2, x))
    )
    product = raw / overlap if coefficient >= OVERLAP_REFUSE and overlap > 0 else None
    warning = None
    if not opt.valid:
        # Issue #29: an arbitrage-invalid option density is not multiplied into a product. The
        # option and mixture curves are still returned, labelled by `option_valid`.
        product = None
        warning = (
            "option density is invalid ("
            + "; ".join(opt.invalid_reasons)
            + "); no product computed"
        )
    if coefficient < OVERLAP_WARN and opt.valid:
        warning = f"the DCF and option densities overlap by a coefficient of {coefficient:.3f}" + (
            "; the product is not normalised"
            if product is None
            else "; the product is normalised from a thin overlap"
        )
    mixture = 0.5 * dcf + 0.5 * option
    return Combined(
        x,
        dcf,
        option,
        product,
        mixture,
        overlap,
        float(market_price),
        warning,
        float(coefficient),
        bool(opt.valid),
    )


def chain_from_snapshot(
    snapshot, spot: float | None = None, band: tuple[float, float] = (0.6, 1.6)
):
    """Turn an options_platform Snapshot's rows into (strike, type, mid) quotes, keeping only usable
    ones.

    A quote is kept only when it passes the shared quote rule (two-sided, uncrossed, spread within
    MAX_RELATIVE_SPREAD of mid, mid not below intrinsic) and its strike lies within `band` times
    spot.
    Stale zero-bid rows and far-away strikes otherwise swamp the smile.
    """
    from options_platform.data.quotes import checked_mid

    spot = snapshot.spot if spot is None else spot
    quotes = []
    for r in snapshot.rows:
        if not (band[0] * spot <= float(r.strike) <= band[1] * spot):
            continue
        mid, _ = checked_mid(r.bid, r.ask, spot, float(r.strike), r.option_type)
        if mid is None:
            continue
        kind = CALL if str(r.option_type).lower().endswith("call") else PUT
        quotes.append((float(r.strike), kind, mid))
    return quotes


def dividend_statement(dividend: float | None) -> tuple[float, str]:
    """(q, line) for the CLI output (issue #32). Omitting --dividend keeps q = 0, as before, but the
    line says it is assumed, not sourced. Supplying a value states that it was supplied."""
    if dividend is None:
        return 0.0, (
            "dividend yield q = 0.00% ASSUMED: no --dividend given; q = 0 is not sourced "
            "(pass --dividend to set it)"
        )
    return float(dividend), f"dividend yield q = {float(dividend):.2%}, as supplied with --dividend"


def fetch_chain(ticker: str, expiry: date | None, options_src: str):
    """Use the options project's market-data adapter (Yahoo via yfinance, disk cached)."""
    import sys

    if options_src not in sys.path:
        sys.path.insert(0, options_src)
    from options_platform.data.market_data import YFinanceAdapter

    return YFinanceAdapter().fetch(ticker, expiry)


def main(argv=None) -> int:
    import argparse
    import json
    from pathlib import Path

    from .company import analyse_company
    from .revenue_build import SegmentBuild

    p = argparse.ArgumentParser(
        description="DCF belief density combined with the option-implied price density."
    )
    p.add_argument("ticker")
    p.add_argument(
        "--expiry", help="YYYY-MM-DD; default: the nearest listed expiry (may be very short)"
    )
    p.add_argument(
        "--options-src",
        default=str(Path.home() / "options-pricing-model" / "src"),
        help="src folder of the options project",
    )
    p.add_argument("--facts-file", help="XBRL company facts JSON (default: download from SEC)")
    p.add_argument("--build", help="segment revenue build JSON")
    p.add_argument("--years", type=int, default=5)
    p.add_argument("--wacc-build", action="store_true")
    p.add_argument("--per-year", action="store_true")
    p.add_argument(
        "--range-width",
        type=float,
        default=1.0,
        help=(
            "belief range width multiplier. No width is calibrated: in the held-out test of "
            "2026-11-13 (15 companies, 1,078 forecasts) the central 80%% band held 65%% of "
            "outcomes even at 3.0 (95%% interval 55-74%%). See docs/CALIBRATION_PROTOCOL.md"
        ),
    )
    p.add_argument("--draws", type=int, default=5000)
    p.add_argument("--market-price", type=float, help="default: the spot from the option snapshot")
    p.add_argument(
        "--rate", type=float, help="risk-free rate as a decimal; default: from the snapshot"
    )
    p.add_argument(
        "--dividend",
        type=float,
        default=None,
        help="continuous dividend yield, decimal; omitted means q = 0, assumed and stated",
    )
    p.add_argument("--json", help="also write the combined densities to this JSON file")
    args = p.parse_args(argv)

    q, q_line = dividend_statement(args.dividend)
    expiry = date.fromisoformat(args.expiry) if args.expiry else None
    snap = fetch_chain(args.ticker, expiry, args.options_src)
    if snap.expiry is None or snap.spot is None:
        raise SystemExit("no option expiry or spot in the snapshot")
    t = (snap.expiry - date.today()).days / 365.0
    rate = args.rate if args.rate is not None else snap.risk_free_rate
    if rate is None:
        raise SystemExit("no risk-free rate in the snapshot; pass --rate")
    spot = snap.spot
    market = args.market_price if args.market_price is not None else spot

    raw = json.loads(Path(args.facts_file).read_text()) if args.facts_file else None
    analysis = analyse_company(
        args.ticker,
        build=SegmentBuild.from_json(args.build) if args.build else None,
        years=args.years,
        wacc_build=args.wacc_build,
        per_year=args.per_year,
        range_width=args.range_width,
        draws=args.draws,
        backtest=False,
        market_price=market,
        raw=raw,
    )

    quotes = chain_from_snapshot(snap, spot)
    strikes, calls = otm_call_quotes(quotes, spot, rate, t, q)
    opt = option_density(strikes, calls, spot, rate, t, q)
    dcf = analysis.result.column("implied_price")
    out = combine(dcf, opt, market)

    print(
        f"{args.ticker}: option expiry {snap.expiry} ({t * 365:.0f} days), spot ${spot:,.2f}, "
        f"rate {rate:.2%}, market used for comparison ${market:,.2f}"
    )
    print(q_line)
    print(
        f"option smile: {opt.points} OTM strikes, fit error {opt.fit_rmse_vol * 100:.2f} vol points"
    )
    print(f"option-implied price at expiry, mean ${opt.mean():,.2f}; forward ${opt.forward:,.2f}")
    q_opt = opt.quantiles()
    print(
        "option-implied price at expiry p5/p50/p95: "
        + "  ".join(f"${v:,.2f}" for v in q_opt.values())
    )
    print(
        f"option density mapped to today with the forward factor e^(-(r-q)T) = "
        f"{math.exp(-(rate - q) * t):.4f}"
    )
    print("")
    for label, dens in (
        ("DCF beliefs alone", out.dcf),
        ("option market alone", out.option),
        ("combined (product)", out.product),
        ("mixture (50/50)", out.mixture),
    ):
        if dens is None:
            print(
                f"{label:22s} no overlap: the DCF beliefs and the option market price do not meet"
            )
            continue
        s = out.summary(dens)
        print(
            f"{label:22s} p5 ${s['p5']:,.2f}  p50 ${s['p50']:,.2f}  p95 ${s['p95']:,.2f}  "
            f"P(above ${market:,.2f}) {s['p_above_market']:.1%}"
        )
    print(
        f"overlap of DCF and option densities before normalising: {out.overlap:.3g} "
        "(near zero means the DCF and the market disagree)"
    )
    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {
                    "ticker": args.ticker,
                    "expiry": str(snap.expiry),
                    "t_years": t,
                    "rate": rate,
                    "spot": spot,
                    "market_price": market,
                    "grid": out.grid.tolist(),
                    "dcf": out.dcf.tolist(),
                    "option": out.option.tolist(),
                    "product": None if out.product is None else out.product.tolist(),
                    "mixture": out.mixture.tolist(),
                    "overlap": out.overlap,
                }
            )
        )
        print(f"densities written to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
