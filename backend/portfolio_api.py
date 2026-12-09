"""Portfolio tool v2 API (replaces the old Portfolio tab): ledger, holdings, summary,
checks, history."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

try:
    from . import portfolio_engine as pe
except ImportError:  # run as a flat module
    import portfolio_engine as pe

try:
    from . import portfolio_stats as pst
except ImportError:
    import portfolio_stats as pst

router = APIRouter(prefix="/api/pf")
ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent / "data" / "portfolio_v2.json"
SEED = ROOT / "seed" / "portfolio_v2_seed.json"
INFO_CACHE = ROOT.parent / "data" / "pf_info_cache.json"
LOCK = threading.RLock()
BENCH = {"S&P 500": "^GSPC", "NASDAQ": "^IXIC", "TSX": "^GSPTSE"}
_mkt: dict = {}


def load() -> dict:
    with LOCK:
        if not DATA.exists():
            DATA.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(SEED, DATA)
        return json.loads(DATA.read_text())


def save(state: dict) -> None:
    with LOCK:
        tmp = DATA.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1))
        tmp.replace(DATA)


def close_on_or_before(series, date: str) -> float | None:
    """Close on `date`, or the last close before it (weekends, holidays)."""
    import pandas as pd

    s = series.dropna()
    if s.empty:
        return None
    idx = (
        s.index.tz_localize(None)
        if getattr(s.index, "tz", None) is not None
        else s.index
    )
    s = pd.Series(s.values, index=idx)
    s = s[s.index <= pd.Timestamp(date)]
    return float(s.iloc[-1]) if len(s) else None


def _sym(state: dict, tk: str) -> tuple[str, str]:
    m = state.get("symbols", {}).get(tk)
    return (m["yahoo"], m["ccy"]) if m else (tk.replace(".", "-"), "USD")


def market(state: dict, tickers: list[str], start: str) -> dict:
    """Daily USD closes for tickers and benchmarks since `start` (5 minute cache)."""
    import pandas as pd
    import yfinance as yf

    syms = {tk: _sym(state, tk) for tk in tickers}
    need = sorted({s for s, _ in syms.values()} | set(BENCH.values()) | {"CADUSD=X"})
    key = (tuple(need), start)
    hit = _mkt.get("v")
    if hit and hit[0] == key and time.time() - hit[1] < 300:
        return hit[2]
    px = yf.download(
        need, start=start, progress=False, auto_adjust=False, threads=True
    )["Close"]
    if isinstance(px, pd.Series):
        px = px.to_frame(need[0])
    px = px.ffill()
    fx = px["CADUSD=X"] if "CADUSD=X" in px else None
    cols = {}
    for tk, (s, ccy) in syms.items():
        if s in px:
            c = px[s]
            cols[tk] = c * fx if (ccy == "CAD" and fx is not None) else c
    close = pd.DataFrame(cols)
    bench = {n: px[s] for n, s in BENCH.items() if s in px}
    out = {
        "close": close,
        "bench": bench,
        "fx": float(fx.dropna().iloc[-1])
        if fx is not None and fx.notna().any()
        else None,
        "fx_series": fx,
    }
    _mkt["v"] = (key, time.time(), out)
    return out


def _info_one(state: dict, tk: str, fx: float | None) -> dict:
    import yfinance as yf

    s, ccy = _sym(state, tk)
    try:
        i = yf.Ticker(s).info or {}
    except Exception:
        i = {}
    k = fx if ccy == "CAD" and fx else 1.0
    tgt = i.get("targetMeanPrice")
    return {
        "target": tgt * k if tgt else None,
        "industry": i.get("industry"),
        "shares_out": i.get("sharesOutstanding"),
        "t": time.time(),
    }


def info_for(state: dict, tickers: list[str], fx: float | None) -> dict:
    cache = json.loads(INFO_CACHE.read_text()) if INFO_CACHE.exists() else {}
    stale = [
        t
        for t in tickers
        if t not in cache or time.time() - cache[t].get("t", 0) > 12 * 3600
    ]
    if stale:
        with ThreadPoolExecutor(8) as ex:
            futs = {t: ex.submit(_info_one, state, t, fx) for t in stale}
            for t, f in futs.items():
                try:
                    cache[t] = f.result(timeout=25)
                except Exception:
                    cache.setdefault(t, {"t": time.time()})
        INFO_CACHE.write_text(json.dumps(cache))
    return cache


def _compute(state: dict) -> dict:
    cap = float(state["config"]["initial_capital"])
    ledger = pe.run_ledger(state["trades"], cap)
    tickers = sorted(ledger["positions"])
    start = (
        dt.date.fromisoformat(state["config"]["inception"]) - dt.timedelta(days=7)
    ).isoformat()
    mk = (
        market(state, tickers, start)
        if tickers
        else {"close": None, "bench": {}, "fx": None}
    )
    prices = {}
    if tickers and mk["close"] is not None:
        for tk in tickers:
            if tk in mk["close"] and mk["close"][tk].notna().any():
                prices[tk] = float(mk["close"][tk].dropna().iloc[-1])
    info = info_for(state, tickers, mk["fx"]) if tickers else {}
    hold = pe.build_holdings(
        ledger, prices, info, state.get("groups", {}), state.get("targets", {})
    )
    summ = pe.summarize(ledger, hold, cap)
    dash = pe.dashboard(hold)
    checks = pe.checks(ledger, hold, summ, dash, cap)
    unc = unconfirmed_currency(state)
    checks.append(
        {
            "name": "Trade currency recorded",
            "ok": not unc,
            "detail": "every non-USD listing has a recorded fill currency"
            if not unc
            else "not recorded, treated as USD: "
            + ", ".join(f"{x['id']} {x['ticker']}" for x in unc)
            + " (set it in the TRADES tab)",
        }
    )
    return {
        "ledger": ledger,
        "holdings": hold,
        "summary": summ,
        "dashboard": dash,
        "market": mk,
        "checks": checks,
    }


@router.get("/overview")
def overview():
    state = load()
    c = _compute(state)
    return {
        "config": state["config"],
        "summary": c["summary"],
        "holdings": c["holdings"],
        "dashboard": c["dashboard"],
        "checks": c["checks"],
        "groups": sorted({*state.get("groups", {}).values(), "Unassigned"}),
        "n_trades": len(state["trades"]),
        "asof": dt.datetime.now().isoformat(timespec="seconds"),
    }


@router.get("/trades")
def trades():
    state = load()
    L = pe.run_ledger(state["trades"], float(state["config"]["initial_capital"]))
    unc = {x["id"] for x in unconfirmed_currency(state)}
    rows = [
        {
            **r,
            "listing_currency": _sym(state, r["ticker"])[1],
            "currency_unconfirmed": r["id"] in unc,
        }
        for r in L["rows"]
    ]
    return {"rows": rows, "cash": L["cash"], "realized": L["realized_total"]}


class TradeIn(BaseModel):
    date: str
    ticker: str
    action: str
    quantity: float
    fill_price: float | None = None  # in the trade currency
    currency: Literal["USD", "CAD"] | None = (
        None  # default: the symbol's listing currency
    )


SUPPORTED_CCY = ("USD", "CAD")


def fx_to_usd(state: dict, ccy: str, date: str, mk: dict | None = None) -> float:
    """USD per unit of `ccy` on `date` (the last CADUSD=X close on or before it). 1.0
    for USD."""
    if ccy == "USD":
        return 1.0
    if ccy != "CAD":
        raise HTTPException(400, f"unsupported currency {ccy}")
    if mk is None:
        start = (dt.date.fromisoformat(date) - dt.timedelta(days=10)).isoformat()
        mk = market(state, [], start)
    fx = mk.get("fx_series")
    rate = close_on_or_before(fx, date) if fx is not None else None
    if not rate:
        raise HTTPException(503, f"no CAD/USD rate found on or before {date}")
    return rate


def priced_fill(local: float, ccy: str, fx: float) -> dict:
    """Trade price fields: the fill in its own currency, the FX rate used, and the USD
    price the ledger uses."""
    return {
        "fill_price": local,
        "currency": ccy,
        "fx_usd": fx,
        "fill_price_usd": local * fx,
    }


@router.post("/trades")
def add_trade(t: TradeIn):
    state = load()
    tk = t.ticker.strip().upper()
    ccy = t.currency or _sym(state, tk)[1]
    try:
        trade_day = dt.date.fromisoformat(t.date)
    except ValueError as err:
        raise HTTPException(400, "date must be YYYY-MM-DD") from err
    # Start a little earlier so a weekend/holiday date can use the prior close.
    start = (trade_day - dt.timedelta(days=10)).isoformat()
    source = "manual"
    if t.fill_price is None:
        mk = market(state, [tk], start)
        usd_px = (
            close_on_or_before(mk["close"][tk], t.date) if tk in mk["close"] else None
        )
        if not usd_px:
            raise HTTPException(
                400,
                f"no fill price given and no market close found on or before {t.date}",
            )
        fx = fx_to_usd(state, ccy, t.date, mk)
        fill = priced_fill(usd_px / fx, ccy, fx)  # market closes are already in USD
        source = "market"
    else:
        if not t.fill_price or t.fill_price <= 0:
            raise HTTPException(400, "fill price must be positive")
        fx = fx_to_usd(
            state, ccy, t.date, market(state, [], start) if ccy != "USD" else None
        )
        fill = priced_fill(float(t.fill_price), ccy, fx)
    next_trade_num = (
        max(
            [int(x["id"][1:]) for x in state["trades"] if str(x["id"])[1:].isdigit()]
            + [-1]
        )
        + 1
    )
    nid = f"T{next_trade_num:03d}"
    new = {
        "id": nid,
        "date": t.date,
        "ticker": tk,
        "action": t.action.upper(),
        "quantity": t.quantity,
        **fill,
        "price_source": source,
    }
    L = pe.run_ledger(
        state["trades"] + [new], float(state["config"]["initial_capital"])
    )
    row = next(r for r in L["rows"] if r["id"] == nid)
    if row["validation"].startswith("INVALID"):
        raise HTTPException(400, row["validation"])
    state["trades"].append(new)
    state.setdefault("groups", {}).setdefault(tk, "Unassigned")
    save(state)
    return {"trade": new, "row": row}


class CurrencyIn(BaseModel):
    currency: Literal["USD", "CAD"]


@router.put("/trades/{tid}/currency")
def set_trade_currency(tid: str, c: CurrencyIn):
    """Record the currency of an existing fill (#24). The fill price is kept as entered;
    a CAD fill is
    converted to USD at the CAD/USD close on its trade date."""
    state = load()
    tr = next((x for x in state["trades"] if x["id"] == tid), None)
    if tr is None:
        raise HTTPException(404, "no such trade")
    fx = fx_to_usd(state, c.currency, str(tr["date"]))
    updated = {**tr, **priced_fill(float(tr["fill_price"]), c.currency, fx)}
    trial = [updated if x["id"] == tid else x for x in state["trades"]]
    L = pe.run_ledger(trial, float(state["config"]["initial_capital"]))
    bad = [r for r in L["rows"] if r["validation"].startswith("INVALID")]
    if bad:
        raise HTTPException(
            400,
            f"that currency would invalidate {bad[0]['id']} ({bad[0]['validation']})",
        )
    state["trades"] = trial
    save(state)
    return {"trade": updated}


def unconfirmed_currency(state: dict) -> list[dict]:
    """Trades in a non-USD listing whose currency was never recorded (treated as USD
    until confirmed)."""
    return [
        x
        for x in state["trades"]
        if "currency" not in x and _sym(state, x["ticker"])[1] != "USD"
    ]


@router.delete("/trades/{tid}")
def del_trade(tid: str):
    state = load()
    keep = [x for x in state["trades"] if x["id"] != tid]
    if len(keep) == len(state["trades"]):
        raise HTTPException(404, "no such trade")
    L = pe.run_ledger(keep, float(state["config"]["initial_capital"]))
    bad = [r for r in L["rows"] if r["validation"].startswith("INVALID")]
    if bad:
        raise HTTPException(
            400,
            f"deleting {tid} would invalidate {bad[0]['id']} ({bad[0]['validation']})",
        )
    state["trades"] = keep
    save(state)
    return {"deleted": tid}


class Val(BaseModel):
    value: float | str | None = None


@router.put("/targets/{ticker}")
def set_target(ticker: str, v: Val):
    state = load()
    tk = ticker.upper()
    if v.value in (None, "", 0):
        state.setdefault("targets", {}).pop(tk, None)
    else:
        state.setdefault("targets", {})[tk] = float(v.value)
    save(state)
    return {"ticker": tk, "target": state["targets"].get(tk)}


@router.put("/groups/{ticker}")
def set_group(ticker: str, v: Val):
    state = load()
    state.setdefault("groups", {})[ticker.upper()] = str(v.value or "Unassigned")
    save(state)
    return {"ticker": ticker.upper(), "group": state["groups"][ticker.upper()]}


class CfgIn(BaseModel):
    initial_capital: float | None = None
    inception: str | None = None


@router.put("/config")
def set_config(c: CfgIn):
    state = load()
    if c.initial_capital:
        state["config"]["initial_capital"] = c.initial_capital
    if c.inception:
        state["config"]["inception"] = c.inception
    save(state)
    return state["config"]


@router.get("/history")
def history():
    state = load()
    cap = float(state["config"]["initial_capital"])
    tickers = sorted(
        {t["ticker"].strip().upper() for t in state["trades"] if t.get("ticker")}
    )
    inc = state["config"]["inception"]
    mk = market(
        state, tickers, (dt.date.fromisoformat(inc) - dt.timedelta(days=7)).isoformat()
    )
    close = mk["close"].loc[inc:]
    dates = [d.strftime("%Y-%m-%d") for d in close.index]
    trades = sorted(state["trades"], key=lambda x: x["date"])
    sh: dict[str, float] = {}
    last_fill: dict[str, float] = {}
    cash = cap
    ti = 0
    values = []
    for d in dates:
        while ti < len(trades) and trades[ti]["date"] <= d:
            t = trades[ti]
            ti += 1
            # USD price, the same field the ledger uses (#24)
            tk = t["ticker"].strip().upper()
            q = float(t["quantity"])
            p = float(t.get("fill_price_usd") or t["fill_price"])
            last_fill[tk] = p
            if t["action"].upper() == "BUY":
                sh[tk] = sh.get(tk, 0) + q
                cash -= q * p
            elif sh.get(tk, 0) >= q:
                sh[tk] -= q
                cash += q * p
        mv = 0.0
        for tk, n in sh.items():
            if n:
                v = float(close[tk].loc[d]) if tk in close else float("nan")
                mv += n * (v if v == v else last_fill.get(tk, 0.0))
        values.append(cash + mv)
    series = {"Portfolio": [round(v, 2) for v in values]}
    for name, s in mk["bench"].items():
        b = s.loc[inc:].reindex(close.index).ffill()
        if b.notna().any():
            b0 = float(b.dropna().iloc[0])
            series[name] = [
                round(float(x) / b0 * cap, 2) if x == x else None for x in b
            ]
    rets = [
        values[i] / values[i - 1] - 1 for i in range(1, len(values)) if values[i - 1]
    ]
    peak, mdd = values[0] if values else cap, 0.0
    for v in values:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    return {
        "dates": dates,
        "series": series,
        "stats": {
            "return": values[-1] / cap - 1 if values else 0,
            "max_drawdown": mdd,
            "best_day": max(rets) if rets else 0,
            "worst_day": min(rets) if rets else 0,
            "days": len(dates),
        },
    }


def _rf() -> float:
    try:
        import yfinance as yf

        v = float(yf.Ticker("^IRX").fast_info.last_price)
        return v / 100 if 0 < v < 20 else 0.04
    except Exception:
        return 0.04


@router.get("/stats")
def stats():
    state = load()
    h = history()
    vals = h["series"]["Portfolio"]
    bench = h["series"].get("S&P 500")
    rf = _rf()
    perf = pst.perf_stats(vals, bench, rf)
    c = _compute(state)
    hold = c["holdings"]
    tickers = [x["ticker"] for x in hold]
    start = (dt.date.today() - dt.timedelta(days=400)).isoformat()
    mk = market(state, tickers, start)
    rets = mk["close"].pct_change().iloc[-252:]
    bret = (
        mk["bench"]["S&P 500"].pct_change().iloc[-252:]
        if "S&P 500" in mk["bench"]
        else None
    )
    risk = pst.risk_decomp(rets, {x["ticker"]: x["weight"] for x in hold}, bret)
    return {"perf": perf, "risk": risk, "rf": rf, "series_days": len(vals)}
