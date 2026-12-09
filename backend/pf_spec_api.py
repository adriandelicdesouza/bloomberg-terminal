"""Spec-shaped portfolio endpoints (docs/spec/frontend/pages/PORT.md, issue #112).

These are thin views over the existing SQLite-backed engine in portfolio_api.py. They do
no
financial maths of their own. Money and quantities are returned as decimal strings. The
Postgres-backed routes, instruments, rates and econ parts of #112 are not built here.
"""

from __future__ import annotations

from collections import defaultdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

try:
    from .portfolio_api import _compute, load
except ImportError:
    from portfolio_api import _compute, load

router = APIRouter(prefix="/api/pf")


def _dec(v) -> str | None:
    if v is None:
        return None
    return f"{float(v):.2f}"


@router.get("/summary")
def summary():
    state = load()
    c = _compute(state)
    s = c["summary"]
    return {
        "nav_usd": _dec(s["value"]),
        "day_pnl_usd": None,  # no intraday history in the current engine
        "total_pnl_usd": _dec(s["gain"]),
        "cash_usd": _dec(s["cash"]),
        "positions": len(c["holdings"]),
        "key_rates": [],
        "as_of": None,
    }


@router.get("/holdings")
def holdings():
    state = load()
    c = _compute(state)
    rows = [
        {
            "id": h["ticker"],
            "display_name": h["ticker"],
            "instrument_id": h["ticker"],
            "asset_class": "EQUITY",
            "qty": f"{h['shares']:.4f}",
            "currency": "USD",
            "last": _dec(h["price"]) if h["priced"] else None,
            "mv_usd": _dec(h["mv"]),
            "total_pnl_pct": f"{h['ret']:.6f}",
            "tp": None,
            "sl": None,
            "near_sl": False,
            "group": h["group"],
        }
        for h in c["holdings"]
    ]
    total = sum(h["mv"] for h in c["holdings"])
    return {"rows": rows, "totals": {"mv_usd": _dec(total)}, "as_of": None}


@router.get("/allocation")
def allocation(by: str = "group"):
    if by != "group":
        raise HTTPException(400, "only by=group is available in this build")
    state = load()
    c = _compute(state)
    total = sum(h["mv"] for h in c["holdings"]) or 0.0
    buckets: dict[str, float] = defaultdict(float)
    for h in c["holdings"]:
        buckets[h["group"]] += h["mv"]
    rows = [
        {
            "bucket": b,
            "current_pct": f"{(mv / total * 100) if total else 0.0:.1f}",
            "target_pct": None,
            "diff_pct": None,
        }
        for b, mv in sorted(buckets.items())
    ]
    return {"rows": rows, "as_of": None}


@router.get("/warnings")
def warnings():
    state = load()
    c = _compute(state)
    rows = [
        {
            "id": f"check-{i}",
            "instrument_id": None,
            "severity": "info" if x["ok"] else "high",
            "message": f"{x['name']}: {x['detail']}",
            "link": None,
        }
        for i, x in enumerate(c["checks"])
        if not x["ok"]
    ]
    return {"rows": rows, "notify_outbound_enabled": False}


# ── TRD: trades (spec path /api/trades). Delegates to the existing ledger code. ──

try:
    from .portfolio_api import TradeIn, add_trade
    from .portfolio_api import trades as _trades_view
except ImportError:
    from portfolio_api import TradeIn, add_trade
    from portfolio_api import trades as _trades_view

trades_router = APIRouter()


@trades_router.get("/api/trades")
def list_trades(limit: int = 200):
    view = _trades_view()
    rows = view["rows"][-limit:] if limit else view["rows"]
    return {
        "rows": rows,
        "next": None,
        "cash": view["cash"],
        "realized": view["realized"],
    }


@trades_router.post("/api/trades")
def post_trade(t: TradeIn):
    return add_trade(t)


# ── WL: watchlist (spec /api/wl). Stored in the portfolio state file under "watchlist".
# ──

try:
    from .portfolio_api import load as _load
    from .portfolio_api import save as _save
except ImportError:
    from portfolio_api import load as _load
    from portfolio_api import save as _save

wl_router = APIRouter()


class WatchIn(BaseModel):
    instrument: str
    tags: list[str] = []


@wl_router.get("/api/wl")
def list_watch():
    state = _load()
    rows = [
        {"ticker": w["ticker"], "tags": w.get("tags", []), "last": None}
        for w in state.get("watchlist", [])
    ]
    return {"rows": rows, "as_of": None}


@wl_router.post("/api/wl")
def add_watch(body: WatchIn):
    tk = body.instrument.strip().upper()
    if not tk or len(tk) > 12:
        raise HTTPException(400, "instrument must be 1 to 12 characters")
    state = _load()
    wl = state.setdefault("watchlist", [])
    row = next((w for w in wl if w["ticker"] == tk), None)
    if row is None:
        row = {"ticker": tk, "tags": []}
        wl.append(row)
    row["tags"] = sorted(
        set(row.get("tags", [])) | {t.strip() for t in body.tags if t.strip()}
    )
    _save(state)
    return {"ticker": tk, "tags": row["tags"], "last": None}


@wl_router.delete("/api/wl/{ticker}")
def delete_watch(ticker: str):
    tk = ticker.strip().upper()
    state = _load()
    wl = state.get("watchlist", [])
    keep = [w for w in wl if w["ticker"] != tk]
    if len(keep) == len(wl):
        raise HTTPException(404, f"{tk} is not on the watchlist")
    state["watchlist"] = keep
    _save(state)
    return {"deleted": tk}
