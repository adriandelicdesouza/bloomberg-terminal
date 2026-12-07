"""Vol screener read route (#112, the SURF rich/cheap shape from #215).

Served under ``/api/surface`` as the VOLS page and SURF spec declare. Values come
from ``market.vol_metrics_daily`` (latest row per underlying). Anything that
needs a model or a join that is not built yet is unavailable with its reason.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.db.models_market import VolMetricsDaily
from app.api.db.models_ref import Instrument
from app.api.deps import SessionDep, iso, money
from app.api.val import Val, missing, ok

router = APIRouter(prefix="/api/surface", tags=["vols"])

SOURCE_NOTE = "market.vol_metrics_daily"


class RichCheapRowOut(BaseModel):
    symbol: str
    last: Val
    iv30: Val
    ivr: Val
    ivp: Val
    rich_cheap: Val
    term_30_90: Val
    skew_25d: Val
    hv20: Val
    iv_hv: Val
    exp_move_1m: Val
    as_of: str


class RichCheapBody(BaseModel):
    status: str
    reason: str | None = None
    rows: list[RichCheapRowOut]
    next: str | None = None
    as_of: str | None = None


def _val(value: Decimal | None, as_of: str, reason: str) -> Val:
    return (
        ok(money(value), SOURCE_NOTE, as_of)
        if value is not None
        else missing(reason, SOURCE_NOTE, as_of)
    )


@router.get("/richcheap", response_model=RichCheapBody)
def richcheap(
    session: SessionDep,
    universe: str = "all",
    sort: str = Query(
        "iv_rank:desc", pattern=r"^(iv_rank|iv30|hv20|iv_hv):(asc|desc)$"
    ),
    limit: int = Query(500, ge=1, le=2000),
) -> dict:
    if universe != "all":
        return {
            "status": "unavailable",
            "reason": f"universe {universe} is not stored; only 'all' is served",
            "rows": [],
            "next": None,
            "as_of": None,
        }
    latest = (
        select(
            VolMetricsDaily.underlying_id,
            func.max(VolMetricsDaily.metrics_date).label("d"),
        )
        .group_by(VolMetricsDaily.underlying_id)
        .subquery()
    )
    rows = session.execute(
        select(VolMetricsDaily, Instrument.display_symbol)
        .join(
            latest,
            (VolMetricsDaily.underlying_id == latest.c.underlying_id)
            & (VolMetricsDaily.metrics_date == latest.c.d),
        )
        .join(Instrument, Instrument.id == VolMetricsDaily.underlying_id)
    ).all()
    if not rows:
        return {
            "status": "unavailable",
            "reason": "no stored vol metrics",
            "rows": [],
            "next": None,
            "as_of": None,
        }

    def sort_key(item):
        m = item[0]
        field, direction = sort.split(":")
        v = {
            "iv_rank": m.iv_rank,
            "iv30": m.iv30,
            "hv20": m.hv20,
            "iv_hv": (m.iv30 / m.hv20)
            if m.iv30 is not None and m.hv20 not in (None, 0)
            else None,
        }[field]
        return (v is None, -v if (direction == "desc" and v is not None) else (v or 0))

    rows = sorted(rows, key=sort_key)[:limit]
    out = []
    for m, symbol in rows:
        as_of = iso(m.metrics_date) or ""
        iv_hv = (
            (m.iv30 / m.hv20)
            if m.iv30 is not None and m.hv20 not in (None, 0)
            else None
        )
        term = (
            (m.iv30 / m.iv90)
            if m.iv30 is not None and m.iv90 not in (None, 0)
            else None
        )
        out.append(
            {
                "symbol": symbol,
                "last": missing(
                    "last price not joined to vol metrics yet"
                ).model_dump(),
                "iv30": _val(m.iv30, as_of, "iv30 not stored").model_dump(),
                "ivr": _val(m.iv_rank, as_of, "iv rank not stored").model_dump(),
                "ivp": _val(
                    m.iv_percentile, as_of, "iv percentile not stored"
                ).model_dump(),
                "rich_cheap": missing(
                    "fair-vol model not stored (rich/cheap needs #215 model)",
                    SOURCE_NOTE,
                    as_of,
                ).model_dump(),
                "term_30_90": (
                    ok(format(term, "f"), SOURCE_NOTE, as_of)
                    if term is not None
                    else missing("iv90 not stored", SOURCE_NOTE, as_of)
                ).model_dump(),
                "skew_25d": _val(
                    m.rr25, as_of, "25-delta risk reversal not stored"
                ).model_dump(),
                "hv20": _val(m.hv20, as_of, "hv20 not stored").model_dump(),
                "iv_hv": (
                    ok(format(iv_hv, "f"), SOURCE_NOTE, as_of)
                    if iv_hv is not None
                    else missing("iv30 or hv20 not stored", SOURCE_NOTE, as_of)
                ).model_dump(),
                "exp_move_1m": missing(
                    "expected move not computed for stored metrics", SOURCE_NOTE, as_of
                ).model_dump(),
                "as_of": as_of,
            }
        )
    as_of_all = max(r["as_of"] for r in out)
    return {"status": "ok", "rows": out, "next": None, "as_of": as_of_all}
