"""Valuation engine API: assumptions in, probability densities, polytope geometry,
options and audit valuations out.

Merges the DCF belief/polytope system (nd_geometry), the options pricing library
(options_platform), the research
platform's deterministic engine (erp_engine) and the small dcf_core package. They are
installed from packages/ (editable path dependencies in requirements.txt).
Runs take 30 to 90 seconds, so work happens in background jobs that the page polls.
"""

from __future__ import annotations

import math
import threading
import time
import uuid
from datetime import date
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

try:  # package import in tests, flat import when run as a script
    from . import dividends as vd_dividends
    from . import valuation_defaults as vd
except ImportError:
    import dividends as vd_dividends
    import valuation_defaults as vd

DEBT_SPREAD = vd.DEBT_SPREAD / 100  # shared with the classic DCF (#17)

router = APIRouter(prefix="/api/engine", tags=["engine"])
_jobs: dict[str, dict] = {}
_lock = threading.Lock()
MAX_JOBS = 40


class Assumptions(BaseModel):
    ticker: str
    overrides: dict[str, list[float]] = Field(
        default_factory=dict, description="driver -> [low, base, high]"
    )
    years: int = Field(
        10, ge=1, le=10
    )  # ten years: five is too short for the growth fade of a fast grower
    wacc_build: bool = True
    per_year: bool = False
    range_width: float = Field(1.0, ge=0.25, le=6.0)
    draws: int = Field(4000, ge=500, le=20000)
    correlation: str = Field("prior", pattern="^(none|prior|historical)$")
    market_price: float | None = None
    include_options: bool = True
    expiry: date | None = None
    seed: int = 0


def _finite(x):
    """JSON-safe number: NaN and infinities become None."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def _clean(obj):
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.floating, float, np.integer)):
        return _finite(obj)
    if isinstance(obj, np.ndarray):
        return _clean(obj.tolist())
    return obj


def _thin(x, y, n: int = 220):
    x, y = np.asarray(x), np.asarray(y)
    if len(x) <= n:
        return x, y
    idx = np.linspace(0, len(x) - 1, n).astype(int)
    return x[idx], y[idx]


def _polytope_mesh(vertices: np.ndarray) -> dict:
    """Triangulated surface of the convex hull of output points, for a 3D mesh plot."""
    from scipy.spatial import ConvexHull

    hull = ConvexHull(vertices)
    used = np.unique(hull.simplices)
    remap = {int(v): i for i, v in enumerate(used)}
    tri = [[remap[int(a)] for a in s] for s in hull.simplices]
    pts = vertices[used]
    return {
        "x": pts[:, 0],
        "y": pts[:, 1],
        "z": pts[:, 2],
        "i": [t[0] for t in tri],
        "j": [t[1] for t in tri],
        "k": [t[2] for t in tri],
        "volume": float(hull.volume),
    }


def _tornado(model, output: str = "implied_price") -> list[dict]:
    """One-at-a-time swings: the output with each input at its low and high, all others
    at base."""
    base = model.base_case()
    centre = model.evaluate(base)[output]
    rows = []
    for item in model.inputs:
        vals = []
        for end in (item.low, item.high):
            try:
                vals.append(model.evaluate({**base, item.name: end})[output])
            except ValueError:
                vals.append(None)
        if None in vals:
            continue
        rows.append(
            {
                "name": item.name,
                "low_value": vals[0],
                "high_value": vals[1],
                "swing": abs(vals[1] - vals[0]),
            }
        )
    rows.sort(key=lambda r: -r["swing"])
    return {"centre": centre, "rows": rows[:14]}


def _drivers(analysis) -> list[dict]:
    spec = analysis.company.drivers
    out = []
    for item in analysis.model.inputs:
        stem = (
            item.name.rsplit("_y", 1)[0]
            if "_y" in item.name and item.name.rsplit("_y", 1)[1].isdigit()
            else item.name
        )
        d = spec.get(stem)
        out.append(
            {
                "name": item.name,
                "low": item.low,
                "base": item.base,
                "high": item.high,
                "unit": item.unit,
                "source": getattr(d, "source", "") if d is not None else "model input",
            }
        )
    return out


def _distribution(analysis, market: float) -> dict:
    res = analysis.result
    grid, dens = _thin(*res.density("implied_price"))
    q = res.quantiles("implied_price")
    prices = res.column("implied_price")
    return {
        "grid": grid,
        "density": dens,
        "quantiles": {f"p{int(k * 100)}": v for k, v in q.items()},
        "mean": float(np.mean(prices)),
        "sd": float(np.std(prices)),
        "base_case": float(
            analysis.model.evaluate(analysis.model.base_case())["implied_price"]
        ),
        "p_above_market": float(analysis.reverse.prob_at_or_above),
        "market_percentile": float(analysis.reverse.belief_percentile),
        "correlated": analysis.correlation is not None,
        "sd_independent": None
        if analysis.independent is None
        else float(analysis.independent.column("implied_price").std()),
        "feasible_interval": list(res.support("implied_price")),
    }


def _reverse(analysis) -> dict:
    imp = sorted(
        (d for d in analysis.reverse.implied.values() if np.isfinite(d.implied_mean)),
        key=lambda d: -abs(d.shift_in_sd),
    )[:15]
    story = analysis.story
    return {
        "lines": analysis.reverse.lines(),
        "implied": [
            {
                "name": d.name,
                "belief_mean": d.prior_mean,
                "implied_mean": d.implied_mean,
                "p10": d.implied_p10,
                "p90": d.implied_p90,
                "shift_sd": d.shift_in_sd,
            }
            for d in imp
        ],
        "story": None
        if story is None
        else {
            "reachable": story.reachable,
            "cost": story.cost,
            "achieved": story.achieved,
            "lines": story.lines(),
            "moves": sorted(
                (
                    {"name": k, "half_widths": v, "value": story.values[k]}
                    for k, v in story.moves.items()
                ),
                key=lambda r: -abs(r["half_widths"]),
            )[:12],
        },
    }


def _polytope(analysis, sample: int = 1200) -> dict:
    res = analysis.result
    names = list(res.model.output_names)
    feasible = res.feasible
    mesh = _polytope_mesh(feasible.vertices[:, :3])
    rng = np.random.default_rng(0)
    idx = rng.choice(
        len(res.outputs), size=min(sample, len(res.outputs)), replace=False
    )
    pts = res.outputs[idx][:, :3]
    return {
        "outputs": names[:3],
        "mesh": mesh,
        "draws": {"x": pts[:, 0], "y": pts[:, 1], "z": pts[:, 2]},
        "bounds": {
            n: list(map(float, b))
            for n, b in zip(names, feasible.bounds(), strict=False)
        },
        "hull_lines": [] if analysis.hull is None else analysis.hull.lines(),
        "roles": {} if analysis.hull is None else analysis.hull.roles,
        "vertices": int(len(feasible.vertices)),
        "facets": int(len(feasible.equations)),
    }


def _base_paths(analysis):
    """Base-case revenue path and per-year driver lists, read from the model's own base
    inputs."""
    from nd_geometry.dcf import _at, wacc_of

    model, build = analysis.model, analysis.build
    v = model.base_case()
    revs = list(build.revenues(v))
    n = len(revs) - 1
    cols = {
        k: [
            _at(v, k, t, 0.0 if k == "other_reinvest_pct" else None)
            for t in range(1, n + 1)
        ]
        for k in (
            "ebit_margin",
            "tax_rate",
            "capex_pct",
            "da_pct",
            "nwc_pct",
            "other_reinvest_pct",
        )
    }
    growth = [revs[t] / revs[t - 1] - 1 for t in range(1, n + 1)]
    return v, revs, growth, cols, wacc_of(v), v["terminal_growth"]


# Engine audit, reframed (04-engines-and-analytics.md "Engine audit, reframed").
# erp_engine is the
# baseline. Four rows: the engine itself, the dcf_core oracle, the belief median and the
# prior run.
# Limits: the oracle gap is at most 2% after aligning its convention, the engine must
# sit inside
# the 10-90% belief band, and the prior run may move at most 10% unless a new filing
# explains it.
AUDIT_ORACLE_MAX_GAP_PCT = 2.0
AUDIT_PRIOR_MAX_CHANGE_PCT = 10.0
AUDIT_BELIEF_QUANTILES = (0.1, 0.5, 0.9)


def _gap_pct(value: float, base: float) -> float:
    return (value - base) / abs(base) * 100


def _is_finite(x) -> bool:
    return x is not None and math.isfinite(x)


def audit_checks(audit: dict) -> dict:
    """Four audit rows against the erp_engine baseline, each pass / flag / unavailable /
    error.

    `audit` holds: `erp_engine` ({"price"} or {"error"}), `dcf_core` (same shape, priced
    with
    mid-year discounting so it matches the engine), `belief` ({"p10", "p50", "p90"} or
    {"error"}
    or None when there are no draws) and `prior_run` ({"price", "new_filing"} or None
    when no
    earlier run is stored). Overall: "fail" if any row is flagged, "incomplete" if any
    row
    errored, otherwise "ok". Unavailable rows do not change the overall status.
    """
    eng = audit.get("erp_engine") or {}
    base = eng.get("price")
    engine_ok = _is_finite(base) and base != 0
    rows = []

    if engine_ok:
        rows.append(
            {
                "row": "engine",
                "value": base,
                "gap_pct": None,
                "status": "baseline",
                "reason": None,
            }
        )
    else:
        rows.append(
            {
                "row": "engine",
                "value": None,
                "gap_pct": None,
                "status": "error",
                "reason": eng.get("error") or "no price from erp_engine",
            }
        )

    oracle = audit.get("dcf_core") or {}
    price = oracle.get("price")
    if "error" in oracle:
        rows.append(_row("oracle", None, None, "error", oracle["error"]))
    elif not engine_ok:
        rows.append(
            _row("oracle", None, None, "unavailable", "erp_engine did not price")
        )
    elif not _is_finite(price) or price == 0:
        rows.append(_row("oracle", None, None, "unavailable", "dcf_core gave no price"))
    else:
        gap = _gap_pct(price, base)
        status = "flag" if abs(gap) > AUDIT_ORACLE_MAX_GAP_PCT else "pass"
        rows.append(_row("oracle", price, gap, status, None))

    belief = audit.get("belief")
    if belief is None:
        rows.append(_row("belief_median", None, None, "unavailable", "no belief draws"))
    elif "error" in belief:
        rows.append(_row("belief_median", None, None, "error", belief["error"]))
    elif not engine_ok:
        rows.append(
            _row("belief_median", None, None, "unavailable", "erp_engine did not price")
        )
    else:
        lo, mid, hi = belief["p10"], belief["p50"], belief["p90"]
        inside = lo <= base <= hi
        gap = _gap_pct(mid, base)  # belief median relative to the engine value
        rows.append(
            _row(
                "belief_median",
                mid,
                gap,
                "pass" if inside else "flag",
                None
                if inside
                else f"engine value {base:.2f} outside the 10-90% band "
                f"[{lo:.2f}, {hi:.2f}]",
            )
        )

    prior = audit.get("prior_run")
    if prior is None:
        rows.append(_row("prior_run", None, None, "unavailable", "no stored prior run"))
    elif not engine_ok:
        rows.append(
            _row("prior_run", None, None, "unavailable", "erp_engine did not price")
        )
    elif not _is_finite(prior.get("price")) or prior["price"] == 0:
        rows.append(
            _row(
                "prior_run", None, None, "unavailable", "stored prior run has no price"
            )
        )
    else:
        change = _gap_pct(base, prior["price"])
        if abs(change) <= AUDIT_PRIOR_MAX_CHANGE_PCT:
            status, reason = "pass", None
        elif prior.get("new_filing"):
            status, reason = "pass", "change above 10% explained by a new filing"
        else:
            status, reason = "flag", "change above 10% with no new filing"
        rows.append(_row("prior_run", prior["price"], change, status, reason))

    statuses = {r["status"] for r in rows}
    status = (
        "fail" if "flag" in statuses else "incomplete" if "error" in statuses else "ok"
    )
    return {"status": status, "rows": rows}


def _row(name, value, gap, status, reason) -> dict:
    return {
        "row": name,
        "value": value,
        "gap_pct": gap,
        "status": status,
        "reason": reason,
    }


def _audit(analysis, prior_run: dict | None = None) -> dict:
    """Audit the base case with erp_engine as the baseline.

    erp_engine runs with its full trace (trace=True), so the audit keeps the input and
    output
    hashes. dcf_core is the test oracle: it is priced with mid-year discounting to match
    the
    engine's convention. `prior_run` is the last stored valuation ({"price",
    "new_filing"}); the
    caller supplies it once runs are persisted (M2), and it is None until then.
    """

    out: dict = {
        "erp_engine": None,
        "dcf_core": None,
        "belief": None,
        "prior_run": prior_run,
    }
    v, revs, growth, cols, wacc, tg = _base_paths(analysis)
    co = analysis.company
    n = len(growth)
    try:  # baseline: erp_engine, traced
        from decimal import Decimal as D

        from erp_engine.api import run_valuation
        from erp_engine.core.timeline import Convention
        from erp_engine.inputs import (
            Bridge,
            Method,
            Operating,
            Shares,
            Terminal,
            TerminalForm,
            ValuationInputs,
            YearDrivers,
        )

        years = tuple(
            YearDrivers(
                D(repr(growth[t])),
                D(repr(cols["ebit_margin"][t])),
                D(repr(cols["tax_rate"][t])),
                D(repr(cols["da_pct"][t])),
                D(repr(cols["capex_pct"][t] + cols["other_reinvest_pct"][t])),
                D(repr(cols["nwc_pct"][t])),
            )
            for t in range(n)
        )
        today = date.today()
        nd = co.net_debt
        inp = ValuationInputs(
            method=Method.FCFF,
            currency="USD",
            balance_sheet_date=today,
            valuation_date=today,
            convention=Convention.MID_PERIOD,
            operating=Operating(
                D(repr(revs[0])), D(repr(cols["nwc_pct"][0] * revs[0])), years
            ),
            terminal=Terminal(TerminalForm.SIMPLE, D(repr(tg))),
            shares=Shares(D(repr(co.shares)), today),
            discount_rates=(D(repr(wacc)),),
            bridge=Bridge(debt=D(repr(max(nd, 0.0))), cash=D(repr(max(-nd, 0.0)))),
        )
        res = run_valuation(inp, trace=True)
        out["erp_engine"] = {
            "price": float(res.per_share.value),
            "enterprise_value": float(res.primary.value),
            "terminal_share": float(res.terminal_share),
            "diluted_shares": float(res.diluted_shares),
            "warnings": [str(w) for w in getattr(res.validation, "warnings", [])][:5],
            "engine_version": res.engine_version,
            "input_hash": res.input_hash[:12],
            "output_hash": res.output_hash[:12],
        }
    # the engine is strict about inputs; show why instead of failing the run
    except Exception as error:
        out["erp_engine"] = {"error": f"{type(error).__name__}: {error}"}

    try:  # oracle: dcf_core, nwc as a share of revenue, mid-year to match the engine
        from dcf_core.forecast import forecast_ufcf
        from dcf_core.valuation import calculate_dcf

        ufcf = forecast_ufcf(
            revs[0],
            growth,
            cols["ebit_margin"],
            cols["tax_rate"],
            cols["da_pct"],
            [
                c + o
                for c, o in zip(
                    cols["capex_pct"], cols["other_reinvest_pct"], strict=False
                )
            ],
            cols["nwc_pct"],
        )
        r = calculate_dcf(
            ufcf,
            wacc,
            tg,
            max(co.net_debt, 0.0),
            max(-co.net_debt, 0.0),
            co.shares,
            mid_year=True,
        )
        out["dcf_core"] = {
            "price": r.get("share_price") or r.get("implied_share_price")
        }
    except Exception as error:
        out["dcf_core"] = {"error": f"{type(error).__name__}: {error}"}

    # belief: the median and 10-90% band of the draws, each valued by the same engine
    try:
        if analysis.result is None:
            raise ValueError("no belief draws")
        q = analysis.result.quantiles("implied_price", AUDIT_BELIEF_QUANTILES)
        out["belief"] = {"p10": q[0.1], "p50": q[0.5], "p90": q[0.9]}
    except Exception as error:
        out["belief"] = {"error": f"{type(error).__name__}: {error}"}

    out.update(audit_checks(out))
    out["notes"] = [
        "Baseline is erp_engine (traced). Oracle: dcf_core with mid-year discounting, "
        "which must agree "
        f"within {AUDIT_ORACLE_MAX_GAP_PCT:.0f}%. Belief median: the engine value must "
        "sit inside the "
        "10-90% band of the draws. Prior run: a change above "
        f"{AUDIT_PRIOR_MAX_CHANGE_PCT:.0f}% is flagged unless a new filing explains it."
    ]
    return out


def _options(analysis, market: float, expiry: date | None) -> dict:
    """Option chain -> smile, risk-neutral density, ATM Greeks and expected move,
    combined with the DCF density."""
    import math
    from dataclasses import asdict

    from nd_geometry.option_combine import (
        chain_from_snapshot,
        combine,
        implied_vol_call,
        option_density,
        otm_call_quotes,
    )
    from options_platform.data.market_data import YFinanceAdapter
    from options_platform.domain import OptionType
    from options_platform.pricing.bsm import bsm_greeks

    ticker = analysis.company.ticker
    if (
        expiry is None
    ):  # the nearest expiry can be days away; prefer the first one at least 30 days out
        try:
            import yfinance as yf

            listed = [date.fromisoformat(x) for x in yf.Ticker(ticker).options]
            far = [x for x in listed if (x - date.today()).days >= 30]
            expiry = far[0] if far else (listed[-1] if listed else None)
        except Exception:
            expiry = None
    snap = YFinanceAdapter(cache_dir=DATA_CACHE / "options").fetch(ticker, expiry)
    if snap.spot is None or snap.expiry is None or snap.risk_free_rate is None:
        raise ValueError(
            "no spot, expiry or risk-free rate for this ticker's option chain"
        )
    t = (snap.expiry - date.today()).days / 365.0
    if t <= 0:
        raise ValueError(f"the {snap.expiry} expiry has passed")
    spot, rate = float(snap.spot), float(snap.risk_free_rate)
    dy = vd_dividends.trailing_dividend_yield(ticker, spot)  # (#29) None when unknown
    q = float(dy["value"]) if dy else 0.0
    quotes = chain_from_snapshot(snap, spot)
    strikes, calls = otm_call_quotes(quotes, spot, rate, t, q)
    opt = option_density(strikes, calls, spot, rate, t, q)
    combo = combine(analysis.result.column("implied_price"), opt, spot)
    smile = []
    for k, c in zip(strikes, calls, strict=False):
        iv = implied_vol_call(float(c), spot, float(k), t, rate, q)
        if iv is not None:
            smile.append({"strike": float(k), "iv": iv})
    atm = min(smile, key=lambda p: abs(p["strike"] - spot)) if smile else None
    greeks = None
    if atm:
        vol, k = atm["iv"], atm["strike"]
        greeks = {
            kind: asdict(bsm_greeks(spot, k, t, rate, vol, ot, q))
            for kind, ot in (("call", OptionType.CALL), ("put", OptionType.PUT))
        }
    grid, dcf_c = _thin(combo.grid, combo.dcf)
    _, opt_c = _thin(combo.grid, combo.option)
    _, mix_c = _thin(combo.grid, combo.mixture)
    prod_c = _thin(combo.grid, combo.product)[1] if combo.product is not None else None
    return {
        "expiry": str(snap.expiry),
        "days": round(t * 365),
        "spot": spot,
        "rate": rate,
        "strikes_used": opt.points,
        "fit_error_vol_points": opt.fit_rmse_vol * 100,
        "forward": opt.forward,
        "option_mean": opt.mean(),
        "option_quantiles": {f"p{int(k * 100)}": v for k, v in opt.quantiles().items()},
        "smile": smile,
        "atm": atm,
        "atm_greeks": greeks,
        "expected_move": None
        if not atm
        else {
            "pct": atm["iv"] * math.sqrt(t),
            "dollars": spot * atm["iv"] * math.sqrt(t),
        },
        "chart": {
            "grid": grid,
            "dcf": dcf_c,
            "option": opt_c,
            "mixture": mix_c,
            "product": prod_c,
        },
        "combined": {
            "product": combo.summary(combo.product),
            "mixture": combo.summary(combo.mixture),
            "dcf_alone": combo.summary(combo.dcf),
            "option_alone": combo.summary(combo.option),
            "overlap": combo.overlap,
        },
        "dividend_yield": dy,
        "q": q,
        "note": (
            "Option density is brought to today with the forward factor e^(-(r-q)T), "
            "an assumption. "
            + (
                f"q = {q:.2%} ({dy['source']}, as of {dy['as_of']})."
                if dy
                else "No dividend data: q assumed 0."
            )
        ),
    }


DATA_CACHE = Path(__file__).resolve().parent.parent / "data" / "engine_cache"
FINANCIAL_INDUSTRIES = (
    "Banks",
    "Capital Markets",
    "Insurance",
    "Mortgage Finance",
    "Financial Conglomerates",
)
_market_cache: dict[str, tuple[float, dict]] = {}


def is_financial(industry: str | None) -> bool:
    """Banks, brokers and insurers: debt is raw material for them, so an FCFF DCF does
    not value them."""
    return bool(industry) and any(
        industry.startswith(x) or x in industry for x in FINANCIAL_INDUSTRIES
    )


def market_inputs(ticker: str) -> dict:
    """Market-based WACC parts and share count, each with its source; empty parts fall
    back to model defaults.

    rf: US 10-year Treasury yield (FRED DGS10, then ^TNX). Beta: Yahoo 5-year monthly
    beta, Blume-adjusted
    (0.67 b + 0.33) toward 1 and held to 0.5..2.0. Debt weight: total debt over debt
    plus market cap, capped at
    50% (above that a flat credit spread is wrong, and the debt is usually a captive
    finance arm). Cost of debt:
    rf plus the shared spread. These rules live in valuation_defaults and are shared
    with the classic DCF.
    Shares: market cap / price (all share classes), else Yahoo shares outstanding.
    """
    key = ticker.upper()
    hit = _market_cache.get(key)
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    parts: dict[str, tuple[float, float, float]] = {}
    sources: dict[str, str] = {
        "erp": "Damodaran implied ERP for the S&P 500: 4.23% at the start of 2026"
    }
    out = {
        "parts": parts,
        "sources": sources,
        "shares": None,
        "debt": None,
        "industry": None,
        "sector": None,
        "flags": [],
    }
    try:
        import yfinance as yf

        info = yf.Ticker(ticker).info or {}
        px, cap = (
            info.get("currentPrice") or info.get("regularMarketPrice"),
            info.get("marketCap"),
        )
        implied = float(cap) / float(px) if cap and px else None
        out.update(
            shares=implied
            or info.get("impliedSharesOutstanding")
            or info.get("sharesOutstanding"),
            industry=info.get("industry"),
            sector=info.get("sector"),
        )
        rf_pct, rf_source = vd.risk_free_rate()
        rf = rf_pct / 100 if "assumed" not in rf_source else None
        if rf is not None and 0.005 < rf < 0.12:
            parts["rf"] = (rf - 0.0075, rf, rf + 0.0075)
            parts["cost_of_debt"] = (rf + 0.0075, rf + DEBT_SPREAD, rf + 0.035)
            sources["rf"] = f"{rf_source}, +/-0.75%"
            sources["cost_of_debt"] = f"rf + {DEBT_SPREAD:.2%} spread (0.75% to 3.5%)"
        beta = info.get("beta")
        if beta is not None and 0 < float(beta) < 4:
            adj, note = vd.blume_beta(beta)
            parts["equity_beta"] = (max(adj - 0.25, 0.3), adj, adj + 0.25)
            sources["equity_beta"] = f"{note}, +/-0.25"
        mcap, debt = info.get("marketCap"), info.get("totalDebt")
        out["debt"] = float(debt) if debt is not None else None
        if mcap and mcap > 0 and debt is not None:
            raw_w = float(debt) / (float(debt) + float(mcap))
            w = min(raw_w, vd.MAX_DEBT_WEIGHT)
            if raw_w > vd.MAX_DEBT_WEIGHT:
                out["flags"].append("high_leverage")
            parts["debt_weight"] = (max(w - 0.05, 0.0), w, w + 0.05)
            sources["debt_weight"] = (
                f"total debt / (debt + market cap) = {raw_w:.1%}"
                + (", capped at 50%" if raw_w > 0.5 else "")
                + ", +/-5%"
            )
    except (
        Exception
    ) as error:  # no network or no data: the model defaults stand, and the page says so
        sources["error"] = (
            f"market data unavailable ({type(error).__name__}); "
            "WACC parts use model defaults"
        )
    _market_cache[key] = (time.time(), out)
    return out


def run_engine(p: Assumptions, progress=lambda s: None) -> dict:
    from nd_geometry.company import analyse_company
    from nd_geometry.dcf import wacc_of

    DATA_CACHE.mkdir(parents=True, exist_ok=True)
    progress("reading market data for the discount rate")
    mk = market_inputs(p.ticker)
    overrides = {k: tuple(v) for k, v in p.overrides.items()}
    used = {}
    if p.wacc_build:  # the user's own numbers win over market data
        used = {k: v for k, v in mk["parts"].items() if k not in overrides}
        overrides = {**used, **overrides}
    progress("loading filings and running the DCF belief model")
    analysis = analyse_company(
        p.ticker.upper(),
        input_overrides=overrides or None,
        years=p.years,
        wacc_build=p.wacc_build,
        per_year=p.per_year,
        range_width=p.range_width,
        draws=p.draws,
        seed=p.seed,
        correlation=p.correlation,
        backtest=False,
        market_price=p.market_price,
        cache_dir=str(DATA_CACHE),
        market_shares=mk["shares"],
        market_debt=mk["debt"],
    )
    market = analysis.market_price
    quality = list(analysis.company.quality) + mk["flags"]
    if is_financial(mk["industry"]):
        quality.append("financial_company")
    payload = {
        "ticker": analysis.company.ticker,
        "name": analysis.company.name,
        "market_price": market,
        "price_source": analysis.price_source,
        "model": analysis.model.name,
        "inputs": len(analysis.model.inputs),
        "notes": list(analysis.company.notes),
        "company": {
            "base_revenue_m": analysis.company.base_revenue,
            "shares_m": analysis.company.shares,
            "net_debt_m": analysis.company.net_debt,
        },
        "industry": mk["industry"],
        "sector": mk["sector"],
        "quality": quality,
        "net_debt_note": vd.NET_DEBT_NOTE,
        "wacc": {
            "base": wacc_of(analysis.model.base_case())
            if p.wacc_build or "wacc" in analysis.model.base_case()
            else None,
            "parts": {
                k: {
                    "low": v[0],
                    "base": v[1],
                    "high": v[2],
                    "source": mk["sources"].get(k, ""),
                }
                for k, v in used.items()
            },
            "notes": [v for k, v in mk["sources"].items() if k in ("erp", "error")],
        },
    }
    progress("summarising distribution, reverse DCF and polytope")
    payload["drivers"] = _drivers(analysis)
    payload["distribution"] = _distribution(analysis, market)
    payload["reverse"] = _reverse(analysis)
    payload["polytope"] = _polytope(analysis)
    payload["tornado"] = _tornado(analysis.model)
    progress("cross-checking with the research engine and dcf_core")
    payload["audit"] = _audit(analysis)
    payload["options"] = None
    if p.include_options:
        progress("pulling the option chain and combining densities")
        try:
            payload["options"] = _options(analysis, market, p.expiry)
        except Exception as error:
            payload["options"] = {"error": f"{type(error).__name__}: {error}"}
    return _clean(payload)


def _worker(job_id: str, p: Assumptions) -> None:
    job = _jobs[job_id]

    def progress(stage: str) -> None:
        job["stage"] = stage

    try:
        job["result"] = run_engine(p, progress)
        job["status"] = "done"
    except Exception as error:
        job["status"] = "error"
        job["error"] = f"{type(error).__name__}: {error}"
    finally:
        job["finished"] = time.time()


@router.post("/jobs")
def start_job(p: Assumptions):
    with _lock:
        if len(_jobs) >= MAX_JOBS:  # drop the oldest finished jobs
            for key in sorted(_jobs, key=lambda k: _jobs[k]["started"])[
                : MAX_JOBS // 2
            ]:
                if _jobs[key]["status"] != "running":
                    _jobs.pop(key, None)
        if sum(1 for j in _jobs.values() if j["status"] == "running") >= 2:
            raise HTTPException(
                429, "two valuations are already running; wait for one to finish"
            )
        job_id = uuid.uuid4().hex[:12]
        _jobs[job_id] = {
            "status": "running",
            "stage": "queued",
            "started": time.time(),
            "ticker": p.ticker.upper(),
        }
    threading.Thread(target=_worker, args=(job_id, p), daemon=True).start()
    return {"job": job_id}


@router.get("/jobs/{job_id}")
def get_job(job_id: str):
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "unknown job")
    body = {k: job[k] for k in ("status", "stage", "ticker") if k in job}
    body["elapsed"] = round((job.get("finished") or time.time()) - job["started"], 1)
    if job["status"] == "done":
        body["result"] = job["result"]
    if job["status"] == "error":
        body["error"] = job["error"]
    return body


@router.get("/defaults/{ticker}")
def defaults(
    ticker: str, wacc_build: bool = True, per_year: bool = False, years: int = 10
):
    """Filing-based assumption ranges for a ticker, without running the simulation."""
    import json as _json

    from nd_geometry.dcf import company_model
    from nd_geometry.filings import (
        SEC_FACTS_URL,
        cached_get,
        company_from_facts,
        http_get,
        resolve_company,
    )

    DATA_CACHE.mkdir(parents=True, exist_ok=True)
    try:
        cik, symbol, _ = resolve_company(ticker, http_get, str(DATA_CACHE))
        raw = _json.loads(
            cached_get(SEC_FACTS_URL.format(cik=cik), http_get, str(DATA_CACHE))
        )
        mk = market_inputs(symbol)
        co = company_from_facts(
            raw,
            ticker=symbol,
            cik=cik,
            market_shares=mk["shares"],
            market_debt=mk["debt"],
        )
        model, _ = company_model(
            co,
            years=years,
            wacc_build=wacc_build,
            per_year=per_year,
            input_overrides=mk["parts"] if wacc_build else None,
        )
    except Exception as error:
        raise HTTPException(400, f"{type(error).__name__}: {error}") from error
    rows = []
    for item in model.inputs:
        stem = (
            item.name.rsplit("_y", 1)[0]
            if item.name.rsplit("_y", 1)[-1].isdigit()
            else item.name
        )
        d = co.drivers.get(stem)
        src = (
            mk["sources"].get(item.name)
            if wacc_build and item.name in mk["parts"]
            else None
        )
        rows.append(
            {
                "name": item.name,
                "low": item.low,
                "base": item.base,
                "high": item.high,
                "unit": item.unit,
                "source": src
                or (getattr(d, "source", "") if d is not None else "model input"),
            }
        )
    return _clean(
        {
            "ticker": co.ticker,
            "name": co.name,
            "drivers": rows,
            "notes": list(co.notes),
            "quality": list(co.quality)
            + mk["flags"]
            + (["financial_company"] if is_financial(mk["industry"]) else []),
            "industry": mk["industry"],
            "base_revenue_m": co.base_revenue,
            "shares_m": co.shares,
            "net_debt_m": co.net_debt,
        }
    )
