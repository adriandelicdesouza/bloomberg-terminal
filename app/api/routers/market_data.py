"""General market-data endpoints: index constituents and quote / market-cap snapshots.

HEAT and later features call these. Values are Val envelopes (status, value, source,
as_of).
A snapshot still loading comes back ``warming_up`` with the count of symbols pending.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import iso
from app.api.market_cache import MarketCache
from app.api.val import ok_val, unavailable_val

router = APIRouter(prefix="/api/market", tags=["market-data"])
CACHE = MarketCache()
INDEXES = {"sp500": "S&P 500"}
MAX_SYMBOLS = 600
_PCT = Decimal("0.01")


@router.get("/indices/{name}/constituents")
def index_constituents(name: str) -> dict:
    if name not in INDEXES:
        raise HTTPException(status_code=404, detail=f"unknown index {name}")
    state = CACHE.constituents()
    if state.constituents is None:
        if state.constituents_error:
            return unavailable_val(state.constituents_error)
        return {
            "status": "warming_up",
            "reason": f"{INDEXES[name]} constituents are loading",
        }
    rows = [
        {
            "symbol": c.symbol,
            "yahoo_symbol": c.yahoo_symbol,
            "name": c.name,
            "sector": c.sector,
        }
        for c in state.constituents
    ]
    first = state.constituents[0]
    return ok_val(
        {"index": INDEXES[name], "count": len(rows), "constituents": rows},
        first.source,
        iso(first.fetched_at),
    )


@router.get("/quotes")
def quotes(
    symbols: str = Query(..., description="comma-separated yahoo-style symbols"),
) -> dict:
    wanted = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not wanted:
        raise HTTPException(status_code=422, detail="no symbols")
    if len(wanted) > MAX_SYMBOLS:
        raise HTTPException(status_code=422, detail=f"at most {MAX_SYMBOLS} symbols")
    state = CACHE.quotes(wanted)
    rows = []
    for sym in wanted:
        snap = state.quotes.get(sym)
        if snap is None:
            rows.append({"symbol": sym, "status": "warming_up"})
            continue
        chg = None
        if snap.last is not None and snap.previous_close:
            chg = format(
                ((snap.last / snap.previous_close - 1) * 100).quantize(_PCT), "f"
            )
        rows.append(
            {
                "symbol": sym,
                "status": "ok",
                "last": format(snap.last, "f") if snap.last is not None else None,
                "previous_close": format(snap.previous_close, "f")
                if snap.previous_close
                else None,
                "chg_pct": chg,
                "market_cap": format(snap.market_cap, "f")
                if snap.market_cap is not None
                else None,
                "currency": snap.currency,
                "source": snap.source,
                "as_of": iso(snap.fetched_at),
            }
        )
    # The envelope stays ok while rows load: each row says warming_up, so the page can p
    return {
        "status": "ok",
        "reason": f"{len(state.pending)} symbols still loading"
        if state.pending
        else None,
        "value": {"rows": rows},
        "source": "yfinance:fast_info (delayed, unofficial)",
        "as_of": None,
    }
