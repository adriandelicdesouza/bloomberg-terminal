"""Market overview for the MKT page (#112).

Movers are computed from the stored daily closes of equities and ETFs: the
latest close against the one before it. No index or sector series is stored
yet, so those lists are empty and the body says why. Nothing is filled in.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app.api.db.models_market import PriceDaily
from app.api.db.models_ref import Instrument
from app.api.deps import SessionDep, iso
from app.api.val import Val, ok_val, unavailable_val

router = APIRouter(prefix="/api/market", tags=["markets"])

PCT = Decimal("0.01")
TOP_N = 5
NO_INDEX = "no index series stored yet"
NO_SECTOR = "no sector series stored yet"


class IndexRow(BaseModel):
    name: str
    last: Val[str]
    chg_pct: Val[str]


class MoverRow(BaseModel):
    symbol: str
    name: str
    chg_pct: Val[str]
    kind: Literal["gainer", "loser"]


class SectorRow(BaseModel):
    name: str
    chg_pct: Val[str]


class OverviewBody(BaseModel):
    indices: list[IndexRow]
    movers: list[MoverRow]
    sectors: list[SectorRow]
    indices_reason: str
    sectors_reason: str


@router.get("/overview", response_model=Val[OverviewBody])
def overview(session: SessionDep) -> dict:
    rows = session.execute(
        select(
            PriceDaily.instrument_id,
            PriceDaily.trade_date,
            PriceDaily.close,
            PriceDaily.source,
            Instrument.display_symbol,
            Instrument.name,
        )
        .join(Instrument, Instrument.id == PriceDaily.instrument_id)
        .where(Instrument.kind.in_(["equity", "etf"]))
        .order_by(PriceDaily.instrument_id, PriceDaily.trade_date.desc())
    ).all()
    # Two most recent closes per instrument, in one pass over the sorted rows.
    latest: dict[int, list] = {}
    for r in rows:
        bucket = latest.setdefault(r.instrument_id, [])
        if len(bucket) < 2:
            bucket.append(r)
    movers: list[dict] = []
    as_of = None
    source = None
    for bucket in latest.values():
        if len(bucket) < 2:
            continue
        last, prev = bucket[0], bucket[1]
        if prev.close == 0:
            continue
        chg = ((last.close / prev.close - 1) * 100).quantize(PCT)
        as_of = max(as_of, last.trade_date) if as_of else last.trade_date
        source = last.source
        movers.append(
            {
                "symbol": last.display_symbol,
                "name": last.name,
                "chg_pct": ok_val(format(chg, "f"), last.source, iso(last.trade_date)),
                "kind": "gainer" if chg >= 0 else "loser",
                "_chg": chg,
            }
        )
    if not movers:
        return unavailable_val("no daily closes stored for equities or ETFs")
    movers.sort(key=lambda m: m["_chg"], reverse=True)
    gainers = [m for m in movers if m["_chg"] >= 0][:TOP_N]
    losers = [m for m in reversed(movers) if m["_chg"] < 0][:TOP_N]
    out = []
    for m in gainers + losers:
        m.pop("_chg")
        out.append(m)
    body = {
        "indices": [],
        "movers": out,
        "sectors": [],
        "indices_reason": NO_INDEX,
        "sectors_reason": NO_SECTOR,
    }
    return ok_val(body, source or "prices_daily", iso(as_of))
