"""Rates and FX read routes (#112).

FX comes from ``market.fx_daily`` through ``app.api.db.fx_daily.fx_to_usd``,
which never fills a missing day silently. Yield curves come from
``market.yield_curves``. An absent value is ``unavailable``, not zero.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from fastapi import APIRouter, Query
from platform_data.result import Err
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.db.fx_daily import fx_to_usd
from app.api.db.models_market import YieldCurve
from app.api.deps import SessionDep, iso, money, unavailable
from app.api.val_str import Val, missing, ok

router = APIRouter(prefix="/api/rates", tags=["rates"])

DEFAULT_CURVE = "ust_par"
_NO_CURVE = "no stored curve {curve}"
_BP = Decimal(100)
_COMPARE_DAYS = {"1W": 7, "1Y": 365}


class CurveRowOut(BaseModel):
    tenor: Val
    yield_: Val = Field(alias="yield")
    chg_1w_bp: Val
    chg_1y_bp: Val

    model_config = ConfigDict(populate_by_name=True)


class CurveSetOut(BaseModel):
    name: str
    date: str | None
    points: list[dict]


class CurveBody(BaseModel):
    status: str
    reason: str | None = None
    curve_id: str
    curve_date: str | None = None
    curves: list[CurveSetOut]
    rows: list[CurveRowOut]
    source: str | None = None


class KeyRowOut(BaseModel):
    key: str
    label: str
    series_id: str
    value: Val
    chg_bp: Val
    source: str | None


class KeyBody(BaseModel):
    status: str
    reason: str | None = None
    rows: list[KeyRowOut]
    as_of: str | None = None


def _tenor_label(months: int) -> str:
    return f"{months // 12}Y" if months % 12 == 0 else f"{months}M"


def _curve_day(session: Session, curve_id: str, day: dt.date | None) -> dt.date | None:
    stmt = select(func.max(YieldCurve.curve_date)).where(
        YieldCurve.curve_id == curve_id
    )
    if day is not None:
        stmt = stmt.where(YieldCurve.curve_date <= day)
    return session.scalar(stmt)


def _points(session: Session, curve_id: str, day: dt.date) -> dict[int, YieldCurve]:
    rows = session.scalars(
        select(YieldCurve).where(
            YieldCurve.curve_id == curve_id, YieldCurve.curve_date == day
        )
    ).all()
    return {r.tenor_months: r for r in rows}


def _bp_change(now: Decimal, before: Decimal) -> str:
    return format((now - before) * _BP, "f")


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


@router.get("/curve", response_model=CurveBody)
def curve_set(
    session: SessionDep,
    curve: str = DEFAULT_CURVE,
    date: str = "latest",
    compare: str | None = Query(None, description="comma list of 1W,1Y"),
) -> dict:
    curve_id = curve.upper()
    compares = [c.strip().upper() for c in (compare or "").split(",") if c.strip()]
    bad = [c for c in compares if c not in _COMPARE_DAYS]
    if bad:
        return {
            "status": "unavailable",
            "reason": f"unsupported compare {','.join(bad)}",
            "curve_id": curve_id,
            "curves": [],
            "rows": [],
        }
    if date == "latest":
        day = _curve_day(session, curve_id, None)
    else:
        try:
            day = _curve_day(session, curve_id, dt.date.fromisoformat(date))
        except ValueError:
            return {
                "status": "unavailable",
                "reason": f"date must be ISO or latest: {date}",
                "curve_id": curve_id,
                "curves": [],
                "rows": [],
            }
    if day is None:
        return {
            "status": "unavailable",
            "reason": _NO_CURVE.format(curve=curve_id),
            "curve_id": curve_id,
            "curves": [],
            "rows": [],
        }
    today = _points(session, curve_id, day)
    if not today:
        return {
            "status": "unavailable",
            "reason": f"no stored points for {curve_id} on {day.isoformat()}",
            "curve_id": curve_id,
            "curves": [],
            "rows": [],
        }
    source = next(iter(today.values())).source if today else None
    compared: dict[str, dict[int, YieldCurve]] = {}
    compared_days: dict[str, dt.date | None] = {}
    for c in compares:
        cday = _curve_day(session, curve_id, day - dt.timedelta(days=_COMPARE_DAYS[c]))
        compared_days[c] = cday
        compared[c] = _points(session, curve_id, cday) if cday else {}

    curves = [
        {
            "name": "today",
            "date": iso(day),
            "points": [
                {
                    "tenor": _tenor_label(m),
                    "years": format(Decimal(m) / 12, "f"),
                    "yield": str(r.rate),
                }
                for m, r in sorted(today.items())
            ],
        }
    ]
    rows = []
    for m, r in sorted(today.items()):
        row_chg: dict[str, Val] = {}
        for c in ("1W", "1Y"):
            if c not in compares:
                row_chg[c] = missing(f"{c} comparison not requested")
                continue
            prev = compared[c].get(m)
            if prev is None:
                row_chg[c] = missing(f"no stored {c} comparison point for {m}m", source)
            else:
                row_chg[c] = ok(_bp_change(r.rate, prev.rate), source or "", iso(day))
        rows.append(
            {
                "tenor": ok(_tenor_label(m), source or "", iso(day)).model_dump(),
                "yield": ok(str(r.rate), source or "", iso(day)).model_dump(),
                "chg_1w_bp": row_chg["1W"].model_dump(),
                "chg_1y_bp": row_chg["1Y"].model_dump(),
            }
        )
    for c in compares:
        if compared_days[c] is not None:
            curves.append(
                {
                    "name": c,
                    "date": iso(compared_days[c]),
                    "points": [
                        {
                            "tenor": _tenor_label(m),
                            "years": format(Decimal(m) / 12, "f"),
                            "yield": str(p.rate),
                        }
                        for m, p in sorted(compared[c].items())
                    ],
                }
            )
    return {
        "status": "ok",
        "curve_id": curve_id,
        "curve_date": iso(day),
        "curves": curves,
        "rows": rows,
        "source": source,
    }


@router.get("/key", response_model=KeyBody)
def key_rates(session: SessionDep) -> dict:
    """2Y, 10Y and 2s10s from the latest stored UST par curve.

    Change is against the prior stored day.
    """
    curve_id = DEFAULT_CURVE.upper()
    day = _curve_day(session, curve_id, None)
    if day is None:
        return {
            "status": "unavailable",
            "reason": _NO_CURVE.format(curve=curve_id),
            "rows": [],
        }
    today = _points(session, curve_id, day)
    prior_day = _curve_day(session, curve_id, day - dt.timedelta(days=1))
    prior = _points(session, curve_id, prior_day) if prior_day else {}
    src = next(iter(today.values())).source if today else ""

    def level(points: dict[int, YieldCurve], months: int) -> Decimal | None:
        p = points.get(months)
        return p.rate if p is not None else None

    rows = []
    for key, label, months in (("2Y", "2Y Treasury", 24), ("10Y", "10Y Treasury", 120)):
        now = level(today, months)
        before = level(prior, months)
        rows.append(
            {
                "key": key,
                "label": label,
                "series_id": f"{curve_id}:{_tenor_label(months)}",
                "value": ok(str(now), src, iso(day)).model_dump()
                if now is not None
                else missing(f"no {key} point on {day}").model_dump(),
                "chg_bp": (
                    ok(_bp_change(now, before), src, iso(day)).model_dump()
                    if now is not None and before is not None
                    else missing("no prior stored day for change").model_dump()
                ),
                "source": src or None,
            }
        )
    n10, n2 = level(today, 120), level(today, 24)
    p10, p2 = level(prior, 120), level(prior, 24)
    if n10 is not None and n2 is not None:
        spread = n10 - n2
        value = ok(format(spread, "f"), src, iso(day)).model_dump()
    else:
        value = missing("2Y or 10Y point missing").model_dump()
    if n10 is not None and n2 is not None and p10 is not None and p2 is not None:
        chg = ok(_bp_change(spread, p10 - p2), src, iso(day)).model_dump()
    else:
        chg = missing("no prior stored day for change").model_dump()
    rows.append(
        {
            "key": "2s10s",
            "label": "2s10s spread",
            "series_id": f"{curve_id}:10Y-2Y",
            "value": value,
            "chg_bp": chg,
            "source": src or None,
        }
    )
    return {"status": "ok", "rows": rows, "as_of": iso(day)}
