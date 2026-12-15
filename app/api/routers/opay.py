"""OPAY: expiry payoff for a multi-leg option position (paper, before fees).

The maths is the strategies payoff module in ``options_platform``, per share. This
route validates the legs, scales to dollars by the contract multiplier and returns
strings with the multiplier's source. It shows expiry payoff only, not a forecast.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException
from options_platform.strategies.payoff import (
    Leg,
    breakevens,
    intrinsic_payoff,
    net_premium,
    profit,
)
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/opay", tags=["opay"])

# Standard US equity option. No stored contract is passed, so the source is stated.
MULTIPLIER = 100
MULTIPLIER_SOURCE = "convention: standard US equity option, 100 shares per contract"
MAX_LEGS = 4
MAX_PRICE_FACTOR = 2.0


class LegIn(BaseModel):
    kind: Literal["call", "put"]
    side: Literal[1, -1]  # 1 = long (bought), -1 = short (sold)
    strike: str  # decimal text, parsed with Decimal
    premium: str  # per share, decimal text
    quantity: str  # whole contracts, 1 to 1000


class PayoffIn(BaseModel):
    legs: list[LegIn] = Field(min_length=1, max_length=MAX_LEGS)
    spot: str | None = None  # decimal text, optional
    points: int = Field(default=121, ge=11, le=401)


def _positive(text: str, field: str) -> Decimal:
    try:
        d = Decimal(text)
    except InvalidOperation as exc:
        raise HTTPException(
            422, {"code": "bad_number", "detail": f"{field} is not a number"}
        ) from exc
    if not d.is_finite() or d <= 0:
        raise HTTPException(
            422, {"code": "bad_number", "detail": f"{field} must be above zero"}
        )
    return d


def _non_negative(text: str, field: str) -> Decimal:
    try:
        d = Decimal(text)
    except InvalidOperation as exc:
        raise HTTPException(
            422, {"code": "bad_number", "detail": f"{field} is not a number"}
        ) from exc
    if not d.is_finite() or d < 0:
        raise HTTPException(
            422, {"code": "bad_number", "detail": f"{field} cannot be negative"}
        )
    return d


def _contracts(text: str) -> int:
    try:
        n = int(text)
    except ValueError as exc:
        raise HTTPException(
            422, {"code": "bad_number", "detail": "contracts must be a whole number"}
        ) from exc
    if not 1 <= n <= 1000:
        raise HTTPException(
            422,
            {"code": "bad_number", "detail": "contracts must be between 1 and 1000"},
        )
    return n


def _money(x: float) -> str:
    return f"{x:.2f}"


@router.post("/payoff")
def payoff(body: PayoffIn) -> dict:
    legs = [
        Leg(
            kind=leg.kind,
            strike=float(_positive(leg.strike, "strike")),
            side=leg.side,
            premium=float(_non_negative(leg.premium, "premium")),
            quantity=_contracts(leg.quantity),
        )
        for leg in body.legs
    ]
    spot = None if body.spot is None else float(_positive(body.spot, "stock price"))
    top = max(leg.strike for leg in legs) * MAX_PRICE_FACTOR
    if spot is not None:
        top = max(top, spot * MAX_PRICE_FACTOR)
    grid = np.linspace(0.0, top, body.points)
    intrinsic = intrinsic_payoff(legs, grid)
    per_share = profit(legs, grid)
    rows = [
        {
            "price": _money(float(p)),
            "intrinsic_usd": _money(float(i) * MULTIPLIER),
            "profit_usd": _money(float(v) * MULTIPLIER),
        }
        for p, i, v in zip(grid, intrinsic, per_share, strict=True)
    ]
    value: dict = {
        "multiplier": MULTIPLIER,
        "multiplier_source": MULTIPLIER_SOURCE,
        "net_premium_per_share": _money(net_premium(legs)),
        "net_premium_usd": _money(net_premium(legs) * MULTIPLIER),
        "breakevens": [_money(b) for b in breakevens(legs)],
        "rows": rows,
        "note": "Expiry value per position, before fees and costs. Not a forecast.",
    }
    value["chart_points"] = [
        {"x": float(p), "y": float(v) * MULTIPLIER}
        for p, v in zip(grid, per_share, strict=True)
    ]
    if spot is not None:
        at_spot = float(profit(legs, np.array([spot]))[0])
        value["profit_at_spot_usd"] = _money(at_spot * MULTIPLIER)
    return {"status": "ok", "value": value}
