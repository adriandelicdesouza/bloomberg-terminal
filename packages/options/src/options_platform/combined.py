"""Combined view for one ticker: option-implied price density, DCF belief density and the
polytope analysis.

The DCF side is the nd_geometry package in this distribution (src/nd_geometry), imported as a
normal package. Both
packages ship in the one project, so an editable install (`pip install -e .`) is all that is
needed. The option side
uses this project's market-data adapter. Both are on the same spot; see
nd_geometry.option_combine for the method and
docs/METHODOLOGY.md for the full description and known limits.

Estimands of the probabilities in the combined payload:
  - option density and its probabilities (p_above_market on "option_alone"): RISK-NEUTRAL,
    implied by option prices.
    Not a forecast of how often the price will land in a range.
  - DCF belief density and "p_at_or_above_market": a subjective belief about fair value
    (real-world in the sense that
    it is the analyst's belief). Not option-implied and not calibrated out of sample (issue #8).
  - "product" and "mixture": NO DEFINED ESTIMAND. Heuristic agreement scores; see
    PRODUCT_MEANING and
    MIXTURE_MEANING below.
"""

from __future__ import annotations

from datetime import date

import numpy as np
from nd_geometry.company import analyse_company
from nd_geometry.option_combine import (
    chain_from_snapshot,
    combine,
    option_density,
    otm_call_quotes,
)

from options_platform.data.market_data import YFinanceAdapter

PRODUCT_MEANING = (
    "A heuristic agreement score. It multiplies a risk-neutral density by a subjective belief, so "
    "its "
    "probabilities have no defined estimand."
)
MIXTURE_MEANING = (
    "A heuristic 50/50 blend of a subjective DCF belief and a risk-neutral density. It has no "
    "defined estimand "
    "and is not a probability of an outcome under either measure."
)
PRODUCT_CAVEAT = (
    "The product mixes a risk-neutral density with a subjective belief. Treat its probabilities as "
    "a heuristic "
    "agreement score, not as probabilities of an outcome."
)


def _down(x, y, n: int = 240):
    """Thin a curve to about n points so the page stays light."""
    x, y = np.asarray(x), np.asarray(y)
    if len(x) <= n:
        return x.tolist(), y.tolist()
    idx = np.linspace(0, len(x) - 1, n).astype(int)
    return x[idx].tolist(), y[idx].tolist()


# Cost defaults for the combined view (issue #17). The cold run is dominated by the
# support-point search
# (nd_geometry.support), which scales with the number of directions; the draw count barely matters.
# DEFAULT_DIRECTIONS is used for the two belief densities (feasible interval, DCF quantiles,
# probabilities). HULL_DIRECTIONS stays at the historical 200 so the hull report is unchanged.
# See docs/METHODOLOGY.md.
DEFAULT_DIRECTIONS = 100
HULL_DIRECTIONS = 200


def combined_payload(
    ticker: str,
    expiry: date | None = None,
    *,
    draws: int = 3000,
    wacc_build: bool = True,
    per_year: bool = True,
    years: int = 5,
    range_width: float = 1.0,
    dividend: float | None = None,
    directions: int = DEFAULT_DIRECTIONS,
) -> dict:
    snap = YFinanceAdapter().fetch(ticker, expiry)
    if snap.spot is None or snap.expiry is None:
        raise ValueError(f"no spot or option expiry for {ticker}")
    if snap.risk_free_rate is None:
        raise ValueError(f"no risk-free rate available for {ticker}")
    t = (snap.expiry - date.today()).days / 365.0
    if t <= 0:
        raise ValueError(f"the {snap.expiry} expiry has passed")
    spot, rate = float(snap.spot), float(snap.risk_free_rate)

    analysis = analyse_company(
        ticker,
        years=years,
        wacc_build=wacc_build,
        per_year=per_year,
        range_width=range_width,
        draws=draws,
        backtest=False,
        market_price=spot,
        directions=directions,
        hull_directions=HULL_DIRECTIONS,
    )
    q, q_source, q_assumed_zero = resolve_dividend(snap, dividend)
    strikes, calls = otm_call_quotes(chain_from_snapshot(snap, spot), spot, rate, t, q)
    opt = option_density(strikes, calls, spot, rate, t, q)
    dcf = analysis.result.column("implied_price")
    combo = combine(dcf, opt, spot)
    return _assemble(
        ticker, snap, t, spot, rate, (q, q_source, q_assumed_zero), analysis, opt, combo, dcf
    )


def resolve_dividend(snap, dividend: float | None) -> tuple[float, str, bool]:
    """Dividend yield q for a combined run: (q, source, assumed_zero). Never silently zero (#14).

    A caller override wins; otherwise the snapshot's sourced yield; otherwise q = 0, flagged as
    assumed.
    """
    if dividend is not None:
        return float(dividend), "as supplied by the caller", False
    if snap.dividend_yield is not None:
        return float(snap.dividend_yield), snap.dividend_source, False
    return 0.0, "assumed 0: no dividend history was available", True


def _assemble(ticker, snap, t, spot, rate, dividend, analysis, opt, combo, dcf) -> dict:
    q, q_source, q_assumed_zero = dividend
    grid, dcf_curve = _down(combo.grid, combo.dcf)
    _, opt_curve = _down(combo.grid, combo.option)
    _, mix_curve = _down(combo.grid, combo.mixture)
    prod_curve = _down(combo.grid, combo.product)[1] if combo.product is not None else None
    p = np.percentile(dcf, [5, 25, 50, 75, 95])
    implied = sorted(
        (d for d in analysis.reverse.implied.values() if np.isfinite(d.implied_mean)),
        key=lambda d: -abs(d.shift_in_sd),
    )[:10]
    hull = analysis.hull
    return {
        "ticker": ticker,
        "expiry": str(snap.expiry),
        "days": round(t * 365),
        "spot": spot,
        "rate": rate,
        "dividend": q,
        "dividend_source": q_source,
        "q_assumed_zero": q_assumed_zero,
        "chart": {
            "grid": grid,
            "dcf": dcf_curve,
            "option": opt_curve,
            "mixture": mix_curve,
            "product": prod_curve,
        },
        "option": {
            "strikes_used": opt.points,
            "fit_error_vol_points": opt.fit_rmse_vol * 100,
            "mean": opt.mean(),
            "forward": opt.forward,
            "quantiles": {f"p{int(k * 100)}": v for k, v in opt.quantiles().items()},
            "raw_mass": opt.raw_mass,
            "negative_mass_share": opt.negative_mass_share,
            "mean_forward_error": opt.mean_forward_error,
            "mass_below_quotes": opt.mass_below_quotes,
            "mass_above_quotes": opt.mass_above_quotes,
            "warnings": list(opt.warnings),
            # Issue #24: the flag from option_density. When valid is False the smile is still
            # returned, but `density` is not a probability density and must not be presented as one.
            "valid": bool(opt.valid),
            "invalid_reasons": list(opt.invalid_reasons),
        },
        "dcf": {
            "draws": int(len(dcf)),
            "quantiles": {
                "p5": float(p[0]),
                "p25": float(p[1]),
                "p50": float(p[2]),
                "p75": float(p[3]),
                "p95": float(p[4]),
            },
            "p_at_or_above_market": float(analysis.reverse.prob_at_or_above),
            "base_case": float(
                analysis.model.evaluate(analysis.model.base_case())["implied_price"]
            ),
        },
        "combined": {
            "product": combo.summary(combo.product),
            "mixture": combo.summary(combo.mixture),
            "dcf_alone": combo.summary(combo.dcf),
            "option_alone": combo.summary(combo.option),
            "overlap": combo.overlap,
            "overlap_warning": combo.overlap_warning,
            "product_meaning": PRODUCT_MEANING,
        },
        "reverse": {
            "story": analysis.story.lines() if analysis.story is not None else [],
            "implied": [
                {
                    "name": d.name,
                    "belief_mean": float(d.prior_mean),
                    "implied_mean": float(d.implied_mean),
                    "shift_sd": float(d.shift_in_sd),
                }
                for d in implied
            ],
        },
        "hull": None
        if hull is None
        else {
            "dimensions": hull.dimensions,
            "vertices": hull.vertices,
            "facets": hull.facets,
            # Not reported as a number: the inner-approximation volume moves with the direction
            # count (issue #41), so no single value is a result.
            "volume": None,
            "volume_note": "not reported: hull volume is not stable across direction counts (#41)",
            "bounds": {k: list(v) for k, v in hull.bounds.items()},
            "roles": hull.roles,
            "infeasible": hull.infeasible,
            "evaluations": hull.evaluations,
        },
        "explanations": [
            "Option density: the market's risk-neutral view of the price at expiry, from the smile "
            "across strikes. "
            "Its probabilities are risk-neutral, not a forecast of outcome frequencies.",
            "DCF beliefs: fair value per share from the filings-based ranges. "
            "Its probabilities are subjective beliefs.",
            "Combined: the product of the two (both must agree) and a 50/50 mixture. "
            "Near-zero overlap means they disagree.",
            PRODUCT_CAVEAT,
            *([f"Overlap warning: {combo.overlap_warning}."] if combo.overlap_warning else []),
            f"Dividend yield q = {q:.4%} ({q_source}). "
            + ("q = 0 is assumed, not sourced. " if q_assumed_zero else "")
            + "It sets the forward used for the option density.",
            "The option density is brought to today with the forward factor "
            "e^(-(r-q)T), an assumption.",
            *(
                [
                    "Option density INVALID, so it is not a probability distribution: "
                    + "; ".join(opt.invalid_reasons)
                    + "."
                ]
                if not opt.valid
                else []
            ),
            *[f"Option density warning: {w}." for w in opt.warnings],
        ],
    }
