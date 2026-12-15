"""Market overview for the MKT page (#112, #661).

Indices and crypto rows (S&P 500, NASDAQ Composite, S&P/TSX Composite, Bitcoin) come
from their stored daily closes. Sector rows are the SPDR sector ETFs' closes. Movers
are computed from the stored daily closes of equities and ETFs, sector ETFs excluded:
the latest close against the one before it. Every row carries its own value or its
reason; nothing is filled in.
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
from app.market_symbols import INDEX_ROWS, SECTOR_ETFS, SECTOR_SYMBOLS

router = APIRouter(prefix="/api/market", tags=["markets"])

PCT = Decimal("0.01")
TOP_N = 5
NO_CLOSE = "no daily close stored yet"
ONE_CLOSE = "needs two daily closes to compute a change"
NOT_SEEDED = "not in the instrument list yet"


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


def _latest_two(session) -> tuple[dict[int, list], dict[int, tuple]]:
    """Two most recent closes per instrument, and each instrument's symbol data."""
    rows = session.execute(
        select(
            PriceDaily.instrument_id,
            PriceDaily.trade_date,
            PriceDaily.close,
            PriceDaily.source,
            Instrument.display_symbol,
            Instrument.name,
            Instrument.kind,
        )
        .join(Instrument, Instrument.id == PriceDaily.instrument_id)
        .where(Instrument.kind.in_(["equity", "etf", "index", "crypto"]))
        .order_by(PriceDaily.instrument_id, PriceDaily.trade_date.desc())
    ).all()
    latest: dict[int, list] = {}
    meta: dict[int, tuple] = {}
    for r in rows:
        meta[r.instrument_id] = (r.display_symbol, r.name, r.kind)
        bucket = latest.setdefault(r.instrument_id, [])
        if len(bucket) < 2:
            bucket.append(r)
    return latest, meta


def _level_row(bucket: list | None, name: str) -> dict:
    """A Last and Chg % pair for one index or sector row, each with its own reason."""
    if not bucket:
        return {
            "name": name,
            "last": unavailable_val(NO_CLOSE),
            "chg_pct": unavailable_val(NO_CLOSE),
        }
    last = bucket[0]
    last_val = ok_val(
        format(last.close.normalize(), "f"), last.source, iso(last.trade_date)
    )
    if len(bucket) < 2 or bucket[1].close == 0:
        chg = unavailable_val(ONE_CLOSE)
    else:
        pct = ((last.close / bucket[1].close - 1) * 100).quantize(PCT)
        chg = ok_val(format(pct, "f"), last.source, iso(last.trade_date))
    return {"name": name, "last": last_val, "chg_pct": chg}


def _seeded_ids(session, symbols: list[str]) -> dict[str, int]:
    """Instrument ids for the seeded symbols, whether or not they have closes yet."""
    return dict(
        session.execute(
            select(Instrument.display_symbol, Instrument.id).where(
                Instrument.display_symbol.in_(symbols)
            )
        ).all()
    )


@router.get("/overview", response_model=Val[OverviewBody])
def overview(session: SessionDep) -> dict:
    latest, meta = _latest_two(session)
    if not latest:
        return unavailable_val("no daily closes stored")
    ids = _seeded_ids(
        session,
        [s for s, *_ in INDEX_ROWS] + [s for s, _ in SECTOR_ETFS],
    )

    # Indices and crypto, in the order the page shows them.
    indices = []
    for symbol, name, _, _ in INDEX_ROWS:
        iid = ids.get(symbol)
        if iid is None:
            indices.append(
                {
                    "name": name,
                    "last": unavailable_val(NOT_SEEDED),
                    "chg_pct": unavailable_val(NOT_SEEDED),
                }
            )
        else:
            indices.append(_level_row(latest.get(iid), name))

    # Sector ETFs, in the order the page shows them.
    sectors = []
    for symbol, sector in SECTOR_ETFS:
        iid = ids.get(symbol)
        label = f"{sector} ({symbol})"
        if iid is None:
            sectors.append({"name": label, "chg_pct": unavailable_val(NOT_SEEDED)})
        else:
            row = _level_row(latest.get(iid), label)
            sectors.append({"name": label, "chg_pct": row["chg_pct"]})

    # Movers: equities, ETFs and the benchmarks, not sector ETFs or indices.
    movers: list[dict] = []
    as_of = None
    source = None
    for iid, bucket in latest.items():
        symbol, name, kind = meta[iid]
        if kind not in ("equity", "etf") or symbol in SECTOR_SYMBOLS:
            continue
        if len(bucket) < 2 or bucket[1].close == 0:
            continue
        last, prev = bucket[0], bucket[1]
        chg = ((last.close / prev.close - 1) * 100).quantize(PCT)
        as_of = max(as_of, last.trade_date) if as_of else last.trade_date
        source = last.source
        movers.append(
            {
                "symbol": symbol,
                "name": name,
                "chg_pct": ok_val(format(chg, "f"), last.source, iso(last.trade_date)),
                "kind": "gainer" if chg >= 0 else "loser",
                "_chg": chg,
            }
        )
    movers.sort(key=lambda m: m["_chg"], reverse=True)
    gainers = [m for m in movers if m["_chg"] >= 0][:TOP_N]
    losers = [m for m in reversed(movers) if m["_chg"] < 0][:TOP_N]
    out = []
    for m in gainers + losers:
        m.pop("_chg")
        out.append(m)

    any_index = any(r["last"]["status"] == "ok" for r in indices)
    any_sector = any(r["chg_pct"]["status"] == "ok" for r in sectors)
    body = {
        "indices": indices,
        "movers": out,
        "sectors": sectors,
        "indices_reason": "" if any_index else NO_CLOSE,
        "sectors_reason": "" if any_sector else NO_CLOSE,
    }
    as_of_val = as_of or max(
        (b[0].trade_date for b in latest.values() if b), default=None
    )
    return ok_val(body, source or "prices_daily", iso(as_of_val))
