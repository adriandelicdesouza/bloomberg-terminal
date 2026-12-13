"""General market-data endpoints: index constituents and quote / market-cap snapshots.

HEAT and later features call these. Values are Val envelopes (status, value, source,
as_of).
A snapshot still loading comes back ``warming_up`` with the count of symbols pending.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from platform_data.adapters import price_history as ph

from app.api.deps import iso
from app.api.market_cache import MarketCache
from app.api.val import ok_val, unavailable_val
from app.market_store import PgMarketStore
from app.worker.config import conninfo

router = APIRouter(prefix="/api/market", tags=["market-data"])
CACHE = MarketCache(store=PgMarketStore(conninfo))
INDEXES = {"sp500": "S&P 500"}
MAX_SYMBOLS = 600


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
    period: str = Query("1D", description="1D, 1W or 1M"),
) -> dict:
    if period not in ph.PERIOD_BACK:
        raise HTTPException(status_code=422, detail="period must be 1D, 1W or 1M")
    wanted = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not wanted:
        raise HTTPException(status_code=422, detail="no symbols")
    if len(wanted) > MAX_SYMBOLS:
        raise HTTPException(status_code=422, detail=f"at most {MAX_SYMBOLS} symbols")
    state = CACHE.quotes(wanted)
    rows = []
    for sym in wanted:
        closes = state.history.get(sym)
        snap = state.quotes.get(sym)
        chg = ph.period_change([c for _, c in closes], period) if closes else None
        if closes is None:
            rows.append({"symbol": sym, "status": "warming_up"})
            continue
        rows.append(
            {
                "symbol": sym,
                "status": "ok",
                "period": period,
                "last": format(closes[-1][1], "f"),
                "as_of_price": closes[-1][0].isoformat(),
                "chg_pct": format(chg, "f") if chg is not None else None,
                "market_cap": format(snap.market_cap, "f")
                if snap and snap.market_cap is not None
                else None,
                "currency": snap.currency if snap else None,
                "source": ph.SOURCE,
            }
        )
    # The envelope stays ok while rows load; each row says warming_up so the page polls.
    pending = len(state.history_pending)
    return {
        "status": "ok",
        "reason": f"{pending} symbols still loading" if pending else None,
        "value": {"period": period, "rows": rows},
        "source": "yfinance (delayed, unofficial)",
        "as_of": None,
    }
