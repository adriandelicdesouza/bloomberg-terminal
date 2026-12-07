"""Rates and FX read routes (#112).

FX comes from ``market.fx_daily`` through ``app.api.db.fx_daily.fx_to_usd``,
which never fills a missing day silently. Yield curves come from
``market.yield_curves``. An absent value is ``unavailable``, not zero.
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter
from platform_data.result import Err
from sqlalchemy import func, select

from app.api.db.fx_daily import fx_to_usd
from app.api.db.models_market import YieldCurve
from app.api.deps import SessionDep, iso, money, unavailable

router = APIRouter(prefix="/api/rates", tags=["rates"])


@router.get("/fx")
def fx(session: SessionDep, currency: str, date: dt.date | None = None) -> dict:
    day = date or dt.date.today()
    result = fx_to_usd(session, currency.upper(), day)
    if isinstance(result, Err):
        return unavailable(
            result.error.message, kind=result.error.kind, currency=currency.upper()
        )
    v = result.value
    return {
        "status": "ok",
        "item": {
            "currency": v.currency,
            "requested": iso(v.requested),
            "rate_date": iso(v.rate_date),
            "usd_per_unit": money(v.rate),
            "source": v.source,
            "retrieved_at": iso(v.retrieved_at),
            "flags": sorted(v.flags),
        },
    }


@router.get("/curves/{curve_id}")
def curve(session: SessionDep, curve_id: str, date: dt.date | None = None) -> dict:
    day = date
    if day is None:
        day = session.scalar(
            select(func.max(YieldCurve.curve_date)).where(
                YieldCurve.curve_id == curve_id
            )
        )
    if day is None:
        return unavailable(f"no stored curve {curve_id}")
    rows = session.scalars(
        select(YieldCurve)
        .where(YieldCurve.curve_id == curve_id, YieldCurve.curve_date == day)
        .order_by(YieldCurve.tenor_months)
    ).all()
    if not rows:
        return unavailable(f"no stored points for {curve_id} on {day.isoformat()}")
    return {
        "status": "ok",
        "curve_id": curve_id,
        "curve_date": iso(day),
        "items": [
            {
                "tenor_months": r.tenor_months,
                "rate": money(r.rate),
                "source": r.source,
                "vintage": iso(r.vintage),
                "retrieved_at": iso(r.retrieved_at),
            }
            for r in rows
        ],
    }
