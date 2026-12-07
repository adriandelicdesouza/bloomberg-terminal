"""Vol screener read route (#112, the SURF rich/cheap shape from #215).

Served under ``/api/surface`` as the VOLS page and SURF spec declare. Values come
from ``market.vol_metrics_daily`` (latest row per underlying). Anything that
needs a model or a join that is not built yet is unavailable with its reason.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import money
from app.api.val_str import Val, missing, ok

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
