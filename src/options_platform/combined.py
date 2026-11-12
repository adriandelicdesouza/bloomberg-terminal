"""Combined view for one ticker: option-implied price density, DCF belief density and the polytope analysis.

The DCF side is the nd_geometry package embedded in this repository (src/nd_geometry). The option side uses this
project's market-data adapter. Both are on the same spot; see nd_geometry.option_combine for the method and
docs/METHODOLOGY.md for the full description and known limits.

ND_POLYTOPE_SRC is an optional override for the directory added to sys.path. It defaults to this repository's src
folder, so the embedded package is used unless the variable points elsewhere.
"""

from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

import numpy as np

from options_platform.data.market_data import YFinanceAdapter


def _ensure_nd_path() -> None:
    src = os.environ.get("ND_POLYTOPE_SRC", str(Path(__file__).resolve().parents[1]))
    if src not in sys.path:
        sys.path.insert(0, src)


def _down(x, y, n: int = 240):
    """Thin a curve to about n points so the page stays light."""
    x, y = np.asarray(x), np.asarray(y)
    if len(x) <= n:
        return x.tolist(), y.tolist()
    idx = np.linspace(0, len(x) - 1, n).astype(int)
    return x[idx].tolist(), y[idx].tolist()

def combined_payload(ticker: str, expiry: date | None = None, *, draws: int = 3000, wacc_build: bool = True,
                     per_year: bool = True, years: int = 5, range_width: float = 1.0,
                     dividend: float | None = None) -> dict:
    _ensure_nd_path()
    from nd_geometry.company import analyse_company
    from nd_geometry.option_combine import (
        chain_from_snapshot,
        combine,
        option_density,
        otm_call_quotes,
    )

    snap = YFinanceAdapter().fetch(ticker, expiry)
    if snap.spot is None or snap.expiry is None:
        raise ValueError(f"no spot or option expiry for {ticker}")
    if snap.risk_free_rate is None:
        raise ValueError(f"no risk-free rate available for {ticker}")
    t = (snap.expiry - date.today()).days / 365.0
    if t <= 0:
        raise ValueError(f"the {snap.expiry} expiry has passed")
    spot, rate = float(snap.spot), float(snap.risk_free_rate)

    analysis = analyse_company(ticker, years=years, wacc_build=wacc_build, per_year=per_year,
                               range_width=range_width, draws=draws, backtest=False, market_price=spot)
    # The dividend yield comes from the snapshot unless the caller overrides it (#14). It is never silently zero.
    if dividend is not None:
        q, q_source = float(dividend), "as supplied by the caller"
    elif snap.dividend_yield is not None:
        q, q_source = float(snap.dividend_yield), snap.dividend_source
    else:
        q, q_source = 0.0, "assumed 0: no dividend history was available"
    strikes, calls = otm_call_quotes(chain_from_snapshot(snap, spot), spot, rate, t, q)
    opt = option_density(strikes, calls, spot, rate, t, q)
    dcf = analysis.result.column("implied_price")
    combo = combine(dcf, opt, spot)
    return _assemble(ticker, snap, t, spot, rate, (q, q_source), analysis, opt, combo, dcf)

def _assemble(ticker, snap, t, spot, rate, dividend, analysis, opt, combo, dcf) -> dict:
    q, q_source = dividend
    grid, dcf_curve = _down(combo.grid, combo.dcf)
    _, opt_curve = _down(combo.grid, combo.option)
    _, mix_curve = _down(combo.grid, combo.mixture)
    prod_curve = _down(combo.grid, combo.product)[1] if combo.product is not None else None
    p = np.percentile(dcf, [5, 25, 50, 75, 95])
    implied = sorted((d for d in analysis.reverse.implied.values() if np.isfinite(d.implied_mean)),
                     key=lambda d: -abs(d.shift_in_sd))[:10]
    hull = analysis.hull
    return {
        "ticker": ticker,
        "expiry": str(snap.expiry),
        "days": round(t * 365),
        "spot": spot,
        "rate": rate,
        "dividend": q,
        "dividend_source": q_source,
        "chart": {"grid": grid, "dcf": dcf_curve, "option": opt_curve, "mixture": mix_curve, "product": prod_curve},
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
        },
        "dcf": {
            "draws": int(len(dcf)),
            "quantiles": {"p5": float(p[0]), "p25": float(p[1]), "p50": float(p[2]), "p75": float(p[3]),
                          "p95": float(p[4])},
            "p_at_or_above_market": float(analysis.reverse.prob_at_or_above),
            "base_case": float(analysis.model.evaluate(analysis.model.base_case())["implied_price"]),
        },
        "combined": {
            "product": combo.summary(combo.product),
            "mixture": combo.summary(combo.mixture),
            "dcf_alone": combo.summary(combo.dcf),
            "option_alone": combo.summary(combo.option),
            "overlap": combo.overlap,
            "overlap_warning": combo.overlap_warning,
            "product_meaning": "A heuristic agreement score. It multiplies a risk-neutral density by a subjective "
                               "belief, so its probabilities have no defined estimand.",
        },
        "reverse": {
            "story": analysis.story.lines() if analysis.story is not None else [],
            "implied": [{"name": d.name, "belief_mean": float(d.prior_mean), "implied_mean": float(d.implied_mean),
                         "shift_sd": float(d.shift_in_sd)} for d in implied],
        },
        "hull": None if hull is None else {
            "dimensions": hull.dimensions, "vertices": hull.vertices, "facets": hull.facets,
            "volume": hull.volume, "bounds": {k: list(v) for k, v in hull.bounds.items()},
            "roles": hull.roles, "infeasible": hull.infeasible, "evaluations": hull.evaluations,
        },
        "explanations": [
            "Option density: the market's risk-neutral view of the price at expiry, from the smile across strikes.",
            "DCF beliefs: fair value per share from the filings-based ranges.",
            "Combined: the product of the two (both must agree) and a 50/50 mixture. Near-zero overlap means they disagree.",
            "The product mixes a risk-neutral density with a subjective belief. Treat its probabilities as a heuristic "
            "agreement score, not as probabilities of an outcome.",
            *([f"Overlap warning: {combo.overlap_warning}."] if combo.overlap_warning else []),
            f"Dividend yield q = {q:.4%} ({q_source}). It sets the forward used for the option density.",
            "The option density is brought to today with the forward factor e^(-(r-q)T), an assumption.",
            *[f"Option density warning: {w}." for w in opt.warnings],
        ],
    }