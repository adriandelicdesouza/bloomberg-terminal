"""Valuation engine API: assumptions in, probability densities, polytope geometry, options and audit valuations out.

Merges the DCF belief/polytope system (nd_geometry), the options pricing library (options_platform), the research
platform's deterministic engine (erp_engine) and the small dcf_core package. All of it is vendored in backend/vendor.
Runs take 30 to 90 seconds, so work happens in background jobs that the page polls.
"""

from __future__ import annotations

import sys
import threading
import time
import uuid
from datetime import date
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

VENDOR = str(Path(__file__).resolve().parent / "vendor")
if VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)

router = APIRouter(prefix="/api/engine", tags=["engine"])
_jobs: dict[str, dict] = {}
_lock = threading.Lock()
MAX_JOBS = 40


class Assumptions(BaseModel):
    ticker: str
    overrides: dict[str, list[float]] = Field(default_factory=dict, description="driver -> [low, base, high]")
    years: int = Field(5, ge=1, le=10)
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
    return {"x": pts[:, 0], "y": pts[:, 1], "z": pts[:, 2], "i": [t[0] for t in tri],
            "j": [t[1] for t in tri], "k": [t[2] for t in tri], "volume": float(hull.volume)}

def _tornado(model, output: str = "implied_price") -> list[dict]:
    """One-at-a-time swings: the output with each input at its low and high, all others at base."""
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
        rows.append({"name": item.name, "low_value": vals[0], "high_value": vals[1], "swing": abs(vals[1] - vals[0])})
    rows.sort(key=lambda r: -r["swing"])
    return {"centre": centre, "rows": rows[:14]}


def _drivers(analysis) -> list[dict]:
    spec = analysis.company.drivers
    out = []
    for item in analysis.model.inputs:
        stem = item.name.rsplit("_y", 1)[0] if "_y" in item.name and item.name.rsplit("_y", 1)[1].isdigit() else item.name
        d = spec.get(stem)
        out.append({"name": item.name, "low": item.low, "base": item.base, "high": item.high, "unit": item.unit,
                    "source": getattr(d, "source", "") if d is not None else "model input"})
    return out


def _distribution(analysis, market: float) -> dict:
    res = analysis.result
    grid, dens = _thin(*res.density("implied_price"))
    q = res.quantiles("implied_price")
    prices = res.column("implied_price")
    return {
        "grid": grid, "density": dens,
        "quantiles": {f"p{int(k * 100)}": v for k, v in q.items()},
        "mean": float(np.mean(prices)), "sd": float(np.std(prices)),
        "base_case": float(analysis.model.evaluate(analysis.model.base_case())["implied_price"]),
        "p_above_market": float(analysis.reverse.prob_at_or_above),
        "market_percentile": float(analysis.reverse.belief_percentile),
        "correlated": analysis.correlation is not None,
        "sd_independent": None if analysis.independent is None else float(analysis.independent.column("implied_price").std()),
        "feasible_interval": list(res.support("implied_price")),
    }


def _reverse(analysis) -> dict:
    imp = sorted((d for d in analysis.reverse.implied.values() if np.isfinite(d.implied_mean)),
                 key=lambda d: -abs(d.shift_in_sd))[:15]
    story = analysis.story
    return {
        "lines": analysis.reverse.lines(),
        "implied": [{"name": d.name, "belief_mean": d.prior_mean, "implied_mean": d.implied_mean,
                     "p10": d.implied_p10, "p90": d.implied_p90, "shift_sd": d.shift_in_sd} for d in imp],
        "story": None if story is None else {
            "reachable": story.reachable, "cost": story.cost, "achieved": story.achieved, "lines": story.lines(),
            "moves": sorted(({"name": k, "half_widths": v, "value": story.values[k]} for k, v in story.moves.items()),
                            key=lambda r: -abs(r["half_widths"]))[:12]},
    }


def _polytope(analysis, sample: int = 1200) -> dict:
    res = analysis.result
    names = list(res.model.output_names)
    feasible = res.feasible
    mesh = _polytope_mesh(feasible.vertices[:, :3])
    rng = np.random.default_rng(0)
    idx = rng.choice(len(res.outputs), size=min(sample, len(res.outputs)), replace=False)
    pts = res.outputs[idx][:, :3]
    return {
        "outputs": names[:3], "mesh": mesh,
        "draws": {"x": pts[:, 0], "y": pts[:, 1], "z": pts[:, 2]},
        "bounds": {n: list(map(float, b)) for n, b in zip(names, feasible.bounds())},
        "hull_lines": [] if analysis.hull is None else analysis.hull.lines(),
        "roles": {} if analysis.hull is None else analysis.hull.roles,
        "vertices": int(len(feasible.vertices)), "facets": int(len(feasible.equations)),
    }

def _base_paths(analysis):
    """Base-case revenue path and per-year driver lists, read from the model's own base inputs."""
    from nd_geometry.dcf import _at, wacc_of

    model, build = analysis.model, analysis.build
    v = model.base_case()
    revs = list(build.revenues(v))
    n = len(revs) - 1
    cols = {k: [_at(v, k, t, 0.0 if k == "other_reinvest_pct" else None) for t in range(1, n + 1)]
            for k in ("ebit_margin", "tax_rate", "capex_pct", "da_pct", "nwc_pct", "other_reinvest_pct")}
    growth = [revs[t] / revs[t - 1] - 1 for t in range(1, n + 1)]
    return v, revs, growth, cols, wacc_of(v), v["terminal_growth"]


def _audit(analysis) -> dict:
    """Two independent valuations of the base case: the research platform's engine and dcf_core."""
    from nd_geometry.dcf import project

    out: dict = {"polytope_model": None, "erp_engine": None, "dcf_core": None, "notes": []}
    v, revs, growth, cols, wacc, tg = _base_paths(analysis)
    co = analysis.company
    base_price = analysis.model.evaluate(v)["implied_price"]
    out["polytope_model"] = {"price": base_price, "method": "mid-year, Gordon terminal value, other reinvestment included"}
    n = len(growth)
    try:  # research platform engine (Decimal, traced)
        from decimal import Decimal as D

        from erp_engine.api import run_valuation
        from erp_engine.core.timeline import Convention
        from erp_engine.inputs import (Bridge, Method, Operating, Shares, Terminal, TerminalForm, ValuationInputs,
                                       YearDrivers)

        years = tuple(YearDrivers(D(repr(growth[t])), D(repr(cols["ebit_margin"][t])), D(repr(cols["tax_rate"][t])),
                                  D(repr(cols["da_pct"][t])),
                                  D(repr(cols["capex_pct"][t] + cols["other_reinvest_pct"][t])),
                                  D(repr(cols["nwc_pct"][t]))) for t in range(n))
        today = date.today()
        nd = co.net_debt
        inp = ValuationInputs(
            method=Method.FCFF, currency="USD", balance_sheet_date=today, valuation_date=today,
            convention=Convention.MID_PERIOD,
            operating=Operating(D(repr(revs[0])), D(repr(cols["nwc_pct"][0] * revs[0])), years),
            terminal=Terminal(TerminalForm.SIMPLE, D(repr(tg))), shares=Shares(D(repr(co.shares)), today),
            discount_rates=(D(repr(wacc)),),
            bridge=Bridge(debt=D(repr(max(nd, 0.0))), cash=D(repr(max(-nd, 0.0)))))
        res = run_valuation(inp)
        out["erp_engine"] = {"price": float(res.per_share.value), "enterprise_value": float(res.primary.value),
                             "terminal_share": float(res.terminal_share), "diluted_shares": float(res.diluted_shares),
                             "warnings": [str(w) for w in getattr(res.validation, "warnings", [])][:5],
                             "engine_version": res.engine_version, "input_hash": res.input_hash[:12]}
    except Exception as error:  # the engine is strict about inputs; show why instead of failing the run
        out["erp_engine"] = {"error": f"{type(error).__name__}: {error}"}
    try:  # dcf_core: end-of-period discounting, nwc as a share of revenue
        from dcf_core.forecast import forecast_ufcf
        from dcf_core.valuation import calculate_dcf

        ufcf = forecast_ufcf(revs[0], growth, cols["ebit_margin"], cols["tax_rate"], cols["da_pct"],
                             [c + o for c, o in zip(cols["capex_pct"], cols["other_reinvest_pct"])], cols["nwc_pct"])
        r = calculate_dcf(ufcf, wacc, tg, max(co.net_debt, 0.0), max(-co.net_debt, 0.0), co.shares)
        out["dcf_core"] = {"price": r.get("share_price") or r.get("implied_share_price"),
                           "keys": sorted(r), "method": "end-of-period discounting"}
    except Exception as error:
        out["dcf_core"] = {"error": f"{type(error).__name__}: {error}"}
    out["notes"].append("The three differ in conventions (mid-year vs end-of-period, how the first-year working "
                        "capital base is set, stub handling). A gap of a few percent is convention; a large gap is a bug.")
    return out

def _options(analysis, market: float, expiry: date | None) -> dict:
    """Option chain -> smile, risk-neutral density, ATM Greeks and expected move, combined with the DCF density."""
    import math
    from dataclasses import asdict

    from nd_geometry.option_combine import (chain_from_snapshot, combine, implied_vol_call, option_density,
                                            otm_call_quotes)
    from options_platform.data.market_data import YFinanceAdapter
    from options_platform.domain import OptionType
    from options_platform.pricing.bsm import bsm_greeks

    ticker = analysis.company.ticker
    if expiry is None:  # the nearest expiry can be days away; prefer the first one at least 30 days out
        try:
            import yfinance as yf

            listed = [date.fromisoformat(x) for x in yf.Ticker(ticker).options]
            far = [x for x in listed if (x - date.today()).days >= 30]
            expiry = far[0] if far else (listed[-1] if listed else None)
        except Exception:
            expiry = None
    snap = YFinanceAdapter(cache_dir=DATA_CACHE / "options").fetch(ticker, expiry)
    if snap.spot is None or snap.expiry is None or snap.risk_free_rate is None:
        raise ValueError("no spot, expiry or risk-free rate for this ticker's option chain")
    t = (snap.expiry - date.today()).days / 365.0
    if t <= 0:
        raise ValueError(f"the {snap.expiry} expiry has passed")
    spot, rate = float(snap.spot), float(snap.risk_free_rate)
    quotes = chain_from_snapshot(snap, spot)
    strikes, calls = otm_call_quotes(quotes, spot, rate, t)
    opt = option_density(strikes, calls, spot, rate, t)
    combo = combine(analysis.result.column("implied_price"), opt, spot)
    smile = []
    for k, c in zip(strikes, calls):
        iv = implied_vol_call(float(c), spot, float(k), t, rate)
        if iv is not None:
            smile.append({"strike": float(k), "iv": iv})
    atm = min(smile, key=lambda p: abs(p["strike"] - spot)) if smile else None
    greeks = None
    if atm:
        vol, k = atm["iv"], atm["strike"]
        greeks = {kind: asdict(bsm_greeks(spot, k, t, rate, vol, ot))
                  for kind, ot in (("call", OptionType.CALL), ("put", OptionType.PUT))}
    grid, dcf_c = _thin(combo.grid, combo.dcf)
    _, opt_c = _thin(combo.grid, combo.option)
    _, mix_c = _thin(combo.grid, combo.mixture)
    prod_c = _thin(combo.grid, combo.product)[1] if combo.product is not None else None
    return {
        "expiry": str(snap.expiry), "days": round(t * 365), "spot": spot, "rate": rate,
        "strikes_used": opt.points, "fit_error_vol_points": opt.fit_rmse_vol * 100, "forward": opt.forward,
        "option_mean": opt.mean(), "option_quantiles": {f"p{int(k * 100)}": v for k, v in opt.quantiles().items()},
        "smile": smile, "atm": atm, "atm_greeks": greeks,
        "expected_move": None if not atm else {"pct": atm["iv"] * math.sqrt(t), "dollars": spot * atm["iv"] * math.sqrt(t)},
        "chart": {"grid": grid, "dcf": dcf_c, "option": opt_c, "mixture": mix_c, "product": prod_c},
        "combined": {"product": combo.summary(combo.product), "mixture": combo.summary(combo.mixture),
                     "dcf_alone": combo.summary(combo.dcf), "option_alone": combo.summary(combo.option),
                     "overlap": combo.overlap},
        "note": "Option density is brought to today with the forward factor e^(-(r-q)T), an assumption.",
    }


DATA_CACHE = Path(__file__).resolve().parent.parent / "data" / "engine_cache"


def run_engine(p: Assumptions, progress=lambda s: None) -> dict:
    from nd_geometry.company import analyse_company

    DATA_CACHE.mkdir(parents=True, exist_ok=True)
    progress("loading filings and running the DCF belief model")
    analysis = analyse_company(
        p.ticker.upper(), input_overrides={k: tuple(v) for k, v in p.overrides.items()} or None, years=p.years,
        wacc_build=p.wacc_build, per_year=p.per_year, range_width=p.range_width, draws=p.draws, seed=p.seed,
        correlation=p.correlation, backtest=False, market_price=p.market_price, cache_dir=str(DATA_CACHE))
    market = analysis.market_price
    payload = {
        "ticker": analysis.company.ticker, "name": analysis.company.name, "market_price": market,
        "price_source": analysis.price_source, "model": analysis.model.name, "inputs": len(analysis.model.inputs),
        "notes": list(analysis.company.notes), "company": {
            "base_revenue_m": analysis.company.base_revenue, "shares_m": analysis.company.shares,
            "net_debt_m": analysis.company.net_debt},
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
            for key in sorted(_jobs, key=lambda k: _jobs[k]["started"])[: MAX_JOBS // 2]:
                if _jobs[key]["status"] != "running":
                    _jobs.pop(key, None)
        if sum(1 for j in _jobs.values() if j["status"] == "running") >= 2:
            raise HTTPException(429, "two valuations are already running; wait for one to finish")
        job_id = uuid.uuid4().hex[:12]
        _jobs[job_id] = {"status": "running", "stage": "queued", "started": time.time(), "ticker": p.ticker.upper()}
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
def defaults(ticker: str, wacc_build: bool = True, per_year: bool = False, years: int = 5):
    """Filing-based assumption ranges for a ticker, without running the simulation."""
    import json as _json

    from nd_geometry.dcf import company_model
    from nd_geometry.filings import SEC_FACTS_URL, cached_get, company_from_facts, http_get, resolve_company

    DATA_CACHE.mkdir(parents=True, exist_ok=True)
    try:
        cik, symbol, _ = resolve_company(ticker, http_get, str(DATA_CACHE))
        raw = _json.loads(cached_get(SEC_FACTS_URL.format(cik=cik), http_get, str(DATA_CACHE)))
        co = company_from_facts(raw, ticker=symbol, cik=cik)
        model, _ = company_model(co, years=years, wacc_build=wacc_build, per_year=per_year)
    except Exception as error:
        raise HTTPException(400, f"{type(error).__name__}: {error}") from error
    rows = []
    for item in model.inputs:
        stem = item.name.rsplit("_y", 1)[0] if item.name.rsplit("_y", 1)[-1].isdigit() else item.name
        d = co.drivers.get(stem)
        rows.append({"name": item.name, "low": item.low, "base": item.base, "high": item.high, "unit": item.unit,
                     "source": getattr(d, "source", "") if d is not None else "model input"})
    return _clean({"ticker": co.ticker, "name": co.name, "drivers": rows, "notes": list(co.notes),
                   "base_revenue_m": co.base_revenue, "shares_m": co.shares, "net_debt_m": co.net_debt})