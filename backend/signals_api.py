"""Confluence signals API: background job that scores tickers on valuation, relative
value, momentum, analyst and reversion."""

from __future__ import annotations

import json
import math
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

try:
    from . import portfolio_api as pf
    from . import signals_engine as se
except ImportError:
    import portfolio_api as pf
    import signals_engine as se

router = APIRouter(prefix="/api/signals")
DATA = Path(__file__).resolve().parent.parent / "data"
FUND = DATA / "signals_fund.json"
DCF = DATA / "signals_dcf.json"
LATEST = DATA / "signals_latest.json"
JOBS: dict[str, dict] = {}
UNIVERSE = (
    "AAPL MSFT GOOGL AMZN META NVDA AVGO ORCL CRM ADBE JPM BAC WFC C GS MS BLK V MA "
    "UNH JNJ PFE MRK ABBV LLY TMO KO PEP PG COST WMT "
    "MCD HD LOW NKE DIS NFLX XOM CVX COP CAT DE GE HON RTX LMT MMM UPS NEE DUK SO T VZ "
    "CMCSA TXN QCOM INTC AMD CSCO IBM"
).split()
FUND_TTL, DCF_TTL = 12 * 3600, 6 * 3600
# Bump when the DCF engine changes so cached values from the old engine are recomputed.
MODEL_VERSION = "2026-11-11.2"
# Data-quality flags from the engine. EXCLUDE: the DCF says nothing useful, so the
# valuation family is left out.
# LOW_CONF: the DCF is usable but its z-score is halved.
EXCLUDE = {"financial_company", "negative_base_margin", "no_shares", "no_balance_sheet"}
LOW_CONF = {
    "large_cash_gap",
    "stale_balance_sheet",
    "shares_mismatch",
    "high_leverage",
    "no_debt_found",
}


def _jload(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def _fund_one(sym: str) -> dict:
    import yfinance as yf

    try:
        i = yf.Ticker(sym).info or {}
    except Exception:
        i = {}
    return {
        "ps": i.get("priceToSalesTrailing12Months"),
        "pe": i.get("trailingPE"),
        "growth": i.get("revenueGrowth"),
        "margin": i.get("operatingMargins"),
        "roe": i.get("returnOnEquity"),
        "beta": i.get("beta"),
        "target": i.get("targetMeanPrice"),
        "rec": i.get("recommendationMean"),
        "price": i.get("currentPrice") or i.get("regularMarketPrice"),
        "name": i.get("shortName"),
        "sector": i.get("sector"),
        "industry": i.get("industry"),
        "t": time.time(),
    }


def _dcf_one(tk: str, widen_dummy=None) -> dict | None:
    try:
        try:
            from . import engine_api as ea
        except ImportError:
            import engine_api as ea
        r = ea.run_engine(ea.Assumptions(ticker=tk, draws=800, include_options=False))
        d = r["distribution"]
        return {
            "mean": d["mean"],
            "sd": d["sd"],
            "base": d["base_case"],
            "price": r["market_price"],
            "pct": d["market_percentile"],
            "quality": r.get("quality") or [],
            "industry": r.get("industry"),
            "wacc": (r.get("wacc") or {}).get("base"),
            "v": MODEL_VERSION,
            "t": time.time(),
        }
    except Exception as e:
        msg = str(e)
        if (
            "not found in the SEC ticker table" in msg
            or "fewer than three annual revenue" in msg
        ):
            msg = (
                "no US-GAAP filings (non-US filer or not SEC-registered); "
                "DCF not available"
            )
        return {
            "error": f"{type(e).__name__}: {msg[:140]}",
            "v": MODEL_VERSION,
            "t": time.time(),
        }


class JobIn(BaseModel):
    tickers: list[str] = []
    include_holdings: bool = True
    run_dcf: bool = True


def market_weights(holdings: list[dict]) -> dict[str, float | None]:
    """Market-value weights over holdings that have a live price.

    Holdings without a live price get None (unavailable) instead of a
    cost-based stand-in, and are left out of the denominator.
    """
    priced = {h["ticker"]: h["mv"] for h in holdings if h.get("priced")}
    tot = sum(priced.values())
    return {
        h["ticker"]: (
            priced[h["ticker"]] / tot if tot and h["ticker"] in priced else None
        )
        for h in holdings
    }


def _run(job_id: str, p: JobIn) -> None:
    J = JOBS[job_id]
    try:
        import yfinance as yf

        state = pf.load()
        held = sorted({t["ticker"].strip().upper() for t in state["trades"]})
        L = pf.pe.run_ledger(state["trades"], float(state["config"]["initial_capital"]))
        held = sorted(L["positions"]) if p.include_holdings else []
        tickers = sorted(
            {t.strip().upper() for t in p.tickers if t.strip()} | set(held)
        )
        weights = {}
        if held:
            # Same live prices as the portfolio overview (#15), not cost.
            weights = market_weights(pf._compute(state)["holdings"])
        allt = sorted(set(tickers) | set(UNIVERSE))
        sym = {t: pf._sym(state, t)[0] for t in allt}
        J.update(stage="fundamentals", progress=0.05)
        fc = _jload(FUND)
        need = [
            t
            for t in allt
            if sym[t] not in fc
            or time.time() - fc[sym[t]].get("t", 0) > FUND_TTL
            or "industry" not in fc[sym[t]]
        ]
        with ThreadPoolExecutor(8) as ex:
            for t, r in zip(
                need, ex.map(lambda t: _fund_one(sym[t]), need), strict=False
            ):
                fc[sym[t]] = r
        FUND.write_text(json.dumps(fc))
        J.update(stage="prices", progress=0.3)
        px = yf.download(
            sorted(set(sym.values()) | {"^GSPC"}),
            period="2y",
            auto_adjust=True,
            progress=False,
            threads=True,
        )["Close"].ffill()
        bench = px["^GSPC"].values if "^GSPC" in px else None
        J.update(stage="regressions", progress=0.45)
        rows = [
            {
                "ticker": t,
                **{
                    k: fc[sym[t]].get(k)
                    for k in ("ps", "pe", "growth", "margin", "roe", "beta")
                },
            }
            for t in allt
            if sym[t] in fc
        ]
        rel = se.relative_value(rows)
        psig = {}
        for t in allt:
            if sym[t] in px and px[sym[t]].notna().sum() > 130:
                psig[t] = se.price_signals(px[sym[t]].dropna().values, bench)
        for t in allt:
            f = fc.get(sym[t], {})
            price = f.get("price") or (
                float(px[sym[t]].dropna().iloc[-1])
                if sym[t] in px and px[sym[t]].notna().any()
                else None
            )
            psig.setdefault(t, {})
            if f.get("target") and price:
                psig[t]["street_upside"] = f["target"] / price - 1
            psig[t]["rec"] = f.get("rec")
        mom = {t: s["mom_12_1"] for t, s in psig.items() if "mom_12_1" in s}
        mz = (
            dict(zip(mom, se.zscore(se.winsor(list(mom.values()))), strict=False))
            if len(mom) > 5
            else {}
        )
        up = {
            t: s["street_upside"]
            for t, s in psig.items()
            if s.get("street_upside") is not None
        }
        uz = (
            dict(zip(up, se.zscore(se.winsor(list(up.values()))), strict=False))
            if len(up) > 5
            else {}
        )
        rc = {t: s["rec"] for t, s in psig.items() if s.get("rec")}
        rz = (
            dict(zip(rc, se.zscore(-np.array(list(rc.values()), float)), strict=False))
            if len(rc) > 5
            else {}
        )
        dc = _jload(DCF)
        todo = [
            t
            for t in tickers
            if p.run_dcf
            and (
                t not in dc
                or dc[t].get("v") != MODEL_VERSION
                or time.time() - dc[t].get("t", 0) > DCF_TTL
            )
        ]
        done = 0
        if todo:
            with ThreadPoolExecutor(3) as ex:
                for t, r in zip(todo, ex.map(_dcf_one, todo), strict=False):
                    dc[t] = r
                    done += 1
                    J.update(
                        stage=f"DCF {done}/{len(todo)}",
                        progress=0.5 + 0.45 * done / len(todo),
                    )
                    DCF.write_text(json.dumps(dc))
        out = []
        for t in tickers:
            f = fc.get(sym[t], {})
            sg = dict(psig.get(t, {}))
            sg["relative"] = rel["by_ticker"].get(t)
            d = dc.get(t)
            if d and d.get("v") != MODEL_VERSION:
                # computed by an older engine and not rerun (DCF switched off): do not
                # use it
                d = None
            dcf = None
            if d and "mean" in d and d.get("price"):
                q = list(d.get("quality") or [])
                excluded = sorted(set(q) & EXCLUDE)
                conf = 0.5 if set(q) & LOW_CONF else 1.0
                z = (d["mean"] - d["price"]) / (d["sd"] * 2.5) if d["sd"] else 0.0
                dcf = {
                    "z": z * conf,
                    "mean": d["mean"],
                    "sd": d["sd"],
                    "price": d["price"],
                    "base": d["base"],
                    "pct": d["pct"],
                    "quality": q,
                    "excluded": excluded,
                    "conf": conf,
                    "wacc": d.get("wacc"),
                    "industry": d.get("industry"),
                }
                if not excluded:
                    sg["valuation"] = dcf
            xs = {
                "mom": mz.get(t),
                "analyst": (
                    float(np.mean([x for x in (uz.get(t), rz.get(t)) if x is not None]))
                    if (t in uz or t in rz)
                    else None
                ),
            }
            fam = se.families_for(sg, xs)
            out.append(
                {
                    "ticker": t,
                    "name": f.get("name"),
                    "sector": f.get("sector"),
                    "weight": weights.get(t),
                    "held": t in weights,
                    "price": (d or {}).get("price") or f.get("price"),
                    "dcf": dcf,
                    "dcf_error": (d or {}).get("error"),
                    "families": {k: v["z"] for k, v in fam.items()},
                    "detail": {k: v["detail"] for k, v in fam.items()},
                    "rv_ann": sg.get("rv_ann"),
                    "beta_mkt": sg.get("beta_mkt"),
                    "street_upside": sg.get("street_upside"),
                }
            )
        gaps = [
            math.log(r["dcf"]["mean"] / r["dcf"]["price"])
            for r in out
            if r["dcf"]
            and not r["dcf"]["excluded"]
            and r["dcf"]["mean"] > 0
            and r["dcf"]["price"] > 0
        ]
        res = {
            "rows": out,
            "diag": rel["diag"],
            "weights": se.DEFAULT_WEIGHTS,
            "universe_n": len(allt),
            "asof": time.strftime("%Y-%m-%d %H:%M:%S"),
            "widen": se.DEFAULT_WIDEN,
            "model_version": MODEL_VERSION,
            "dcf_bias": float(np.median(gaps)) if len(gaps) >= 5 else None,
            "dcf_bias_n": len(gaps),
            "note": CALIBRATION_NOTE,
        }
        res = rescored(res, RescoreIn())
        LATEST.write_text(json.dumps(res))
        J.update(status="done", progress=1.0, stage="done", result=res)
    except Exception as e:
        J.update(status="error", error=f"{type(e).__name__}: {e}")


CALIBRATION_NOTE = (
    "Calibration is hand-set and unvalidated: the family weights, the 2.5x widening of "
    "the DCF belief sd, the "
    "agreement threshold and the mispricing rule are screening choices, and no "
    "backtest in this repository tests "
    "them (see docs/SIGNALS.md). Banks, insurers, brokers and loss-makers get no DCF "
    "score; names with "
    "data-quality flags count at half weight."
)


class RescoreIn(BaseModel):
    weights: dict[str, float] = Field(default_factory=lambda: dict(se.DEFAULT_WEIGHTS))
    widen: float = Field(se.DEFAULT_WIDEN, ge=1.0, le=4.0)
    thr: float = Field(se.DEFAULT_THR, ge=0.25, le=1.5)
    min_agree: int = Field(se.DEFAULT_MIN_AGREE, ge=2, le=5)
    center: bool = False


def rescored(data: dict, p: RescoreIn) -> dict:
    """Score every row with one set of parameters, server-side (#12)."""
    bad = {
        k: v
        for k, v in p.weights.items()
        if k not in se.DEFAULT_WEIGHTS or not 0 <= v <= 1
    }
    if bad:
        raise HTTPException(
            400, f"unknown family or weight outside 0..1: {sorted(bad)}"
        )
    rows = [
        se.score_row(
            r, p.weights, p.widen, p.thr, p.min_agree, p.center, data.get("dcf_bias")
        )
        for r in data["rows"]
    ]
    return {
        **data,
        "rows": rows,
        "summary": se.summarize_rows(rows),
        "params": p.model_dump(),
    }


@router.post("/rescore")
def rescore(p: RescoreIn):
    """Re-score the latest run with new weights, widening, threshold or centring."""
    if not LATEST.exists():
        raise HTTPException(404, "no signal run yet")
    return rescored(json.loads(LATEST.read_text()), p)


@router.post("/jobs")
def start(p: JobIn):
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "status": "running", "stage": "starting", "progress": 0.0}
    threading.Thread(target=_run, args=(jid, p), daemon=True).start()
    return {"job": jid}


@router.get("/jobs/{jid}")
def poll(jid: str):
    if jid not in JOBS:
        raise HTTPException(404, "no such job")
    return JOBS[jid]


@router.get("/latest")
def latest():
    d = _jload(LATEST)
    if not d:
        raise HTTPException(404, "no signals run yet")
    # Older saved runs carry the retired backtest note and no server scores.
    return rescored({**d, "note": CALIBRATION_NOTE}, RescoreIn())
