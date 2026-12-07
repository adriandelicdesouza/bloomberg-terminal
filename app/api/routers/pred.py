"""Prediction-market read routes (#112, spec 03 `econ.pred_*`).

Prices are the venue's yes price, never a real-time quote. Each row carries its
source and retrieval time.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app.api.db.models_econ import FomcProbability, PredMarket, PredPrice
from app.api.deps import SessionDep, iso, money, not_found, unavailable
from app.api.val_str import Val, missing, ok

router = APIRouter(prefix="/api/pred", tags=["pred"])

VENUES = ("kalshi", "polymarket", "atlfed")
GAP_PTS = Decimal("5")


class FomcBody(BaseModel):
    status: str | None = None
    reason: str | None = None
    current_target: dict
    rows: list[dict]
    venues_status: dict[str, Val]
    as_of: str | None = None


@router.get("/markets")
def markets(session: SessionDep, linked_code: str | None = None) -> dict:
    stmt = select(PredMarket).order_by(PredMarket.id)
    if linked_code:
        stmt = stmt.where(PredMarket.linked_code == linked_code)
    rows = session.scalars(stmt).all()
    if not rows:
        return unavailable("no prediction markets stored")
    return {
        "status": "ok",
        "items": [
            {
                "id": m.id,
                "venue": m.venue,
                "market_id": m.market_id,
                "event": m.event,
                "title": m.title,
                "close_time": iso(m.close_time),
                "linked_code": m.linked_code,
                "source": m.source,
            }
            for m in rows
        ],
    }


@router.get("/markets/{market_id}/prices")
def prices(market_id: int, session: SessionDep, limit: int = 500) -> dict:
    if session.get(PredMarket, market_id) is None:
        raise not_found(f"prediction market {market_id}")
    rows = session.scalars(
        select(PredPrice)
        .where(PredPrice.market_id == market_id)
        .order_by(PredPrice.ts.desc(), PredPrice.id.desc())
        .limit(min(max(limit, 1), 5000))
    ).all()
    if not rows:
        return unavailable("no stored prices for this market")
    return {
        "status": "ok",
        "items": [
            {
                "ts": iso(p.ts),
                "yes_price": money(p.yes_price),
                "volume": money(p.volume),
                "open_interest": money(p.open_interest),
                "source": p.source,
            }
            for p in rows
        ],
    }


def _blend(group: dict[str, FomcProbability], attr: str) -> Val:
    """Unweighted mean of the venues that have a value for ``attr``."""
    vals = [getattr(r, attr) for r in group.values() if getattr(r, attr) is not None]
    if not vals:
        return missing(f"no stored {attr} value")
    mean = sum(vals, Decimal(0)) / len(vals)
    return ok(
        format(mean, "f"),
        ",".join(sorted(group)),
        iso(max(r.retrieved_at for r in group.values())),
    )


@router.get("/fomc", response_model=FomcBody)
def fomc(session: SessionDep) -> dict:
    """Latest stored FOMC probability per meeting and venue, with a simple venue blend.

    The current target range is not stored yet, so it is unavailable. The blend is
    the unweighted mean of the venues that have a value; Gap is the spread of P(cut)
    across venues in points, shown only when two or more venues have values.
    """
    target = missing("current target range not stored (economics layer #77)")
    latest = session.scalars(
        select(FomcProbability).order_by(
            FomcProbability.meeting_date,
            FomcProbability.source,
            FomcProbability.ts.desc(),
        )
    ).all()
    per: dict[dt.date, dict[str, FomcProbability]] = {}
    for r in latest:
        per.setdefault(r.meeting_date, {}).setdefault(r.source.lower(), r)
    as_of_ts = max((r.retrieved_at for r in latest), default=None)
    venues_status = {}
    for v in VENUES:
        seen = [m[v] for m in per.values() if v in m]
        venues_status[v] = (
            ok("available", v, iso(max(r.retrieved_at for r in seen)))
            if seen
            else missing(f"no stored {v} FOMC probabilities")
        )
    rows = []
    for meeting, by_src in sorted(per.items()):
        venues = {
            v: {
                "p_cut": money(by_src[v].p_cut) if v in by_src else None,
                "p_hold": money(by_src[v].p_hold) if v in by_src else None,
                "p_hike": money(by_src[v].p_hike) if v in by_src else None,
                "market_id": None,
            }
            for v in VENUES
            if v in by_src
        }
        flags: list[str] = []
        cuts = [by_src[v].p_cut for v in by_src if by_src[v].p_cut is not None]
        if (
            len(by_src) >= 2
            and len(cuts) >= 2
            and (max(cuts) - min(cuts)) * 100 > GAP_PTS
        ):
            flags.append("venue_gap")

        implied_vals = [
            r.implied_rate for r in by_src.values() if r.implied_rate is not None
        ]
        implied = (
            ok(
                format(sum(implied_vals, Decimal(0)) / len(implied_vals), "f"),
                ",".join(sorted(by_src)),
                iso(as_of_ts),
            )
            if implied_vals
            else missing("no stored implied rate")
        )
        gap = (
            ok(
                format((max(cuts) - min(cuts)) * 100, "f"),
                ",".join(sorted(by_src)),
                iso(as_of_ts),
            )
            if len(cuts) >= 2
            else missing("fewer than two venues have values")
        )
        rows.append(
            {
                "meeting_date": iso(meeting),
                "implied_rate": implied.model_dump(),
                "chg_bp": missing("current target range not stored").model_dump(),
                "p_cut": _blend(by_src, "p_cut").model_dump(),
                "p_hold": _blend(by_src, "p_hold").model_dump(),
                "p_hike": _blend(by_src, "p_hike").model_dump(),
                "venues": venues,
                "gap_pts": gap.model_dump(),
                "flags": flags,
            }
        )
    if not rows:
        return {
            "current_target": target.model_dump(),
            "rows": [],
            "venues_status": {k: v.model_dump() for k, v in venues_status.items()},
            "as_of": None,
            "status": "unavailable",
            "reason": "no FOMC probabilities stored",
        }
    return {
        "current_target": target.model_dump(),
        "rows": rows,
        "venues_status": {k: v.model_dump() for k, v in venues_status.items()},
        "as_of": iso(as_of_ts),
    }
