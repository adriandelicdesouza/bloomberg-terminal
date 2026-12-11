"""FX rate for a trade date, read from the stored FRED rates (#112 entry form).

``GET /api/fx/rate?ccy=CAD&date=2026-12-04`` returns the USD-per-unit rate stored
in ``market.fx_daily`` for that exact date. There is no fallback: if no rate is
stored for the date, the answer is ``unavailable`` with a reason and the flag
``fx_missing``. A value is never guessed or carried forward.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query

from app.api.db.fx_daily import USD, stored_rate_on
from app.api.deps import SessionDep, iso, money
from app.api.val import ok_val

router = APIRouter(prefix="/api/fx", tags=["fx"])
TRADE_TZ = ZoneInfo("America/Toronto")
FLAG_FX_MISSING = "fx_missing"


def today_trade_date() -> dt.date:
    return dt.datetime.now(TRADE_TZ).date()


@router.get("/rate")
def fx_rate(
    session: SessionDep,
    ccy: Annotated[str, Query(min_length=3, max_length=3)],
    date: dt.date | None = None,
) -> dict:
    currency = ccy.upper()
    day = date or today_trade_date()
    if currency == USD:
        return ok_val("1.00000000", "identity", iso(day)) | {
            "requested": iso(day),
            "flags": [],
            "currency": currency,
        }
    row = stored_rate_on(session, currency, day)
    if row is None:
        return {
            "status": "unavailable",
            "reason": f"no stored {currency}/USD rate for {iso(day)}",
            "requested": iso(day),
            "flags": [FLAG_FX_MISSING],
            "currency": currency,
        }
    return ok_val(money(row.rate), row.source, iso(row.rate_date)) | {
        "requested": iso(day),
        "flags": [],
        "currency": currency,
        "retrieved_at": iso(row.retrieved_at),
    }
