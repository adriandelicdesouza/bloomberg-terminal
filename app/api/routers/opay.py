"""OPAY: expiry payoff, Greeks and stored quotes for a multi-leg option position.

The maths is in ``options_platform`` (payoff per share, Black-Scholes Greeks).
This route validates input, scales to dollars by the multiplier and returns decimal text
with the sources it used. Nothing here is a forecast, a trade or a live quote.
"""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal, InvalidOperation
from typing import Literal

import numpy as np
from fastapi import APIRouter, HTTPException
from options_platform.data.quotes import two_sided_mid
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_greeks
from options_platform.strategies.payoff import (
    Leg,
    breakevens,
    intrinsic_payoff,
    net_premium,
    profit,
)
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.db.models_market import OptionChainSnapshot
from app.api.db.models_ref import Instrument, OptionContract
from app.api.deps import SessionDep

router = APIRouter(prefix="/api/opay", tags=["opay"])

# Standard US listed equity option. No stored contract is passed; the source is stated.
MULTIPLIER = 100
MULTIPLIER_SOURCE = "convention: standard US equity option, 100 shares per contract"
MAX_LEGS = 4
MAX_PRICE_FACTOR = 2.0
DAYS_PER_YEAR = 365.0
RATE_NOTE = "risk-free rate taken as 0 unless given; no dividends"


# Vendor IV above 500%, or not above zero, is not a usable vol: show it as missing.
MAX_PLAUSIBLE_IV = Decimal("5")


def _plausible_iv(iv: Decimal | None) -> str | None:
    if iv is None or not iv.is_finite() or iv <= 0 or iv > MAX_PLAUSIBLE_IV:
        return None
    return str(iv.normalize())


class LegIn(BaseModel):
    kind: Literal["call", "put"]
    side: Literal[1, -1]  # 1 = long (bought), -1 = short (sold)
    strike: str  # decimal text, parsed with Decimal
    premium: str  # per share, decimal text
    quantity: str  # whole contracts, 1 to 1000


class PayoffIn(BaseModel):
    legs: list[LegIn] = Field(min_length=1, max_length=MAX_LEGS)
    spot: str | None = None  # decimal text; needed for Greeks and expected move
    vol: str | None = None  # annualised implied vol as a decimal, e.g. 0.35
    days: int | None = Field(default=None, ge=0, le=3650)  # calendar days to expiry
    rate: str = "0"  # annual rate as a decimal, e.g. 0.04
    points: int = Field(default=121, ge=11, le=401)


def _decimal(text: str, field: str) -> Decimal:
    try:
        d = Decimal(text)
    except InvalidOperation as exc:
        raise HTTPException(
            422, {"code": "bad_number", "detail": f"{field} is not a number"}
        ) from exc
    if not d.is_finite():
        raise HTTPException(
            422, {"code": "bad_number", "detail": f"{field} must be a finite number"}
        )
    return d


def _positive(text: str, field: str) -> Decimal:
    d = _decimal(text, field)
    if d <= 0:
        raise HTTPException(
            422, {"code": "bad_number", "detail": f"{field} must be above zero"}
        )
    return d


def _non_negative(text: str, field: str) -> Decimal:
    d = _decimal(text, field)
    if d < 0:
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


def _greek(x: float, digits: int = 4) -> str:
    return f"{x:.{digits}f}"


def _position_greeks(
    body: PayoffIn, spot: float, vol: float, t: float, rate: float
) -> dict:
    """Greeks per leg and for the position (shares, per day, per vol point)."""
    per_leg = []
    total = {"delta": 0.0, "gamma": 0.0, "theta_per_day": 0.0, "vega_per_vol_pt": 0.0}
    for leg in body.legs:
        strike = float(_positive(leg.strike, "strike"))
        qty = _contracts(leg.quantity)
        opt = OptionType.CALL if leg.kind == "call" else OptionType.PUT
        g = bsm_greeks(spot, strike, t, rate, vol, opt)
        weight = leg.side * qty * MULTIPLIER  # shares-equivalent
        leg_row = {
            "kind": leg.kind,
            "side": "long" if leg.side == 1 else "short",
            "strike": leg.strike,
            "delta": _greek(g.delta),
            "gamma": _greek(g.gamma, 6),
            "theta_per_day": _greek(g.theta / DAYS_PER_YEAR),
            "vega_per_vol_pt": _greek(g.vega / 100.0),
        }
        per_leg.append(leg_row)
        total["delta"] += weight * g.delta
        total["gamma"] += weight * g.gamma
        total["theta_per_day"] += weight * g.theta / DAYS_PER_YEAR
        total["vega_per_vol_pt"] += weight * g.vega / 100.0
    return {
        "legs": per_leg,
        "position": {
            "delta_shares": _greek(total["delta"], 2),
            "gamma_shares_per_dollar": _greek(total["gamma"], 4),
            "theta_usd_per_day": _money(total["theta_per_day"]),
            "vega_usd_per_vol_pt": _money(total["vega_per_vol_pt"]),
        },
        "model": "Black-Scholes, European, no dividends, rate " + _greek(rate, 4),
        "vol_used": _greek(vol, 4),
        "days": body.days,
    }


def _metrics(
    rows: list[dict],
    legs: list[Leg],
    spot: float | None,
    vol: float | None,
    t: float | None,
) -> dict:
    profits = [float(r["profit_usd"]) for r in rows]
    best, worst = max(profits), min(profits)
    # The last segment rising means the best profit may lie beyond the range shown.
    open_up = len(profits) >= 2 and profits[-1] > profits[-2]
    m: dict = {
        "max_profit_usd_in_range": _money(best),
        "max_loss_usd_in_range": _money(worst),
        "profit_open_upside": open_up,
        "range_note": "Maximum and minimum are over the price range shown only.",
    }
    if best > 0 and worst < 0:
        m["reward_to_risk_in_range"] = _greek(best / abs(worst), 2)
    if spot is not None and vol is not None and t is not None and t > 0:
        move = spot * vol * math.sqrt(t)
        m["expected_move_1sd_per_share"] = _money(move)
        m["expected_move_1sd_usd_per_contract"] = _money(move * MULTIPLIER)
        m["expected_move_note"] = (
            "One standard deviation of the expiry price, lognormal approximation."
        )
    return m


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
    vol = None if body.vol is None else float(_positive(body.vol, "volatility"))
    rate = float(_decimal(body.rate, "rate"))
    t = None if body.days is None else body.days / DAYS_PER_YEAR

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
        "metrics": _metrics(rows, legs, spot, vol, t),
        "rows": rows,
        "chart_points": [
            {"x": float(p), "y": float(v) * MULTIPLIER}
            for p, v in zip(grid, per_share, strict=True)
        ],
        "note": "Expiry value per position, before fees and costs. Not a forecast.",
    }
    if spot is not None:
        at_spot = float(profit(legs, np.array([spot]))[0])
        value["profit_at_spot_usd"] = _money(at_spot * MULTIPLIER)
    if spot is not None and vol is not None and t is not None and t > 0:
        value["greeks"] = _position_greeks(body, spot, vol, t, rate)
        value["greeks"]["rate_note"] = RATE_NOTE
    return {"status": "ok", "value": value}


def _quote_value(contract: str, session: Session) -> dict:
    inst = session.scalar(
        select(Instrument).where(Instrument.display_symbol == contract)
    )
    if inst is None or inst.kind != "option":
        return {
            "status": "unavailable",
            "reason": f"no option named {contract} is stored",
            "items": [],
        }
    oc = session.get(OptionContract, inst.id)
    if oc is None:
        return {
            "status": "unavailable",
            "reason": "no option contract terms stored",
            "items": [],
        }
    snap = session.scalar(
        select(OptionChainSnapshot)
        .where(OptionChainSnapshot.contract_id == inst.id)
        .order_by(OptionChainSnapshot.snapshot_ts.desc())
        .limit(1)
    )
    terms = {
        "symbol": contract,
        "kind": "call" if oc.right == "C" else "put",
        "strike": str(oc.strike.normalize()),
        "expiry": oc.expiry.isoformat(),
        "multiplier": oc.multiplier,
        "delayed": True,
        "label": "Stored snapshot from the chain feed. Delayed, not live.",
    }
    if snap is None:
        return {
            "status": "unavailable",
            "reason": "no stored quote for this contract",
            "terms": terms,
        }
    snap_date = snap.snapshot_ts.date().isoformat()
    mid, reason = two_sided_mid(
        None if snap.bid is None else float(snap.bid),
        None if snap.ask is None else float(snap.ask),
    )
    quote = {
        "bid": None if snap.bid is None else str(snap.bid.normalize()),
        "ask": None if snap.ask is None else str(snap.ask.normalize()),
        "last": None if snap.last is None else str(snap.last.normalize()),
        "iv": _plausible_iv(snap.iv_vendor),
        "as_of": snap_date,
        "source": snap.source,
        "retrieved_at": snap.retrieved_at.isoformat(),
    }
    if mid is None:
        return {
            "status": "unavailable",
            "reason": reason,
            "terms": terms,
            "quote": quote,
        }
    return {
        "status": "ok",
        "terms": terms,
        "quote": quote,
        "mid": _money(mid),
        "source": snap.source,
        "as_of": snap_date,
    }


@router.get("/quote")
def quote(contract: str, session: SessionDep) -> dict:
    """Latest stored two-sided quote for one option contract. Delayed; never live."""
    symbol = contract.strip().upper()
    if not symbol or len(symbol) > 40:
        raise HTTPException(
            422,
            {
                "code": "bad_contract",
                "detail": "give an option symbol such as MNST261218C00036250",
            },
        )
    return {
        "status": "ok",
        "value": _quote_value(symbol, session),
        "checked_at": dt.datetime.now(dt.UTC).isoformat(),
    }


@router.get("/contracts")
def contracts(underlying: str, session: SessionDep, limit: int = 300) -> dict:
    return {"status": "ok", "value": _chain(underlying, session, limit)}


def _chain(underlying: str, session: SessionDep, limit: int) -> dict:
    """Unexpired stored contracts for one underlying, from its latest chain snapshot.

    A mid appears only when the stored bid and ask pass the quote-lookup checks;
    otherwise it is null with the reason.
    """
    symbol = underlying.strip().upper()
    if not symbol or len(symbol) > 20:
        raise HTTPException(
            422, {"code": "bad_underlying", "detail": "give an underlying ticker"}
        )
    limit = max(1, min(limit, 1000))
    und = session.scalar(
        select(Instrument).where(
            Instrument.display_symbol == symbol, Instrument.kind == "equity"
        )
    )
    today = dt.datetime.now(dt.UTC).date()
    if und is None:
        return {
            "status": "unavailable",
            "reason": f"no equity named {symbol} is stored",
            "items": [],
        }
    last_ts = session.scalar(
        select(OptionChainSnapshot.snapshot_ts)
        .where(OptionChainSnapshot.underlying_id == und.id)
        .order_by(OptionChainSnapshot.snapshot_ts.desc())
        .limit(1)
    )
    if last_ts is None:
        return {
            "status": "unavailable",
            "reason": "no option chain stored for this underlying",
            "items": [],
        }
    pairs = session.execute(
        select(OptionChainSnapshot, OptionContract, Instrument.display_symbol)
        .join(
            OptionContract,
            OptionContract.instrument_id == OptionChainSnapshot.contract_id,
        )
        .join(Instrument, Instrument.id == OptionContract.instrument_id)
        .where(
            OptionChainSnapshot.underlying_id == und.id,
            OptionChainSnapshot.snapshot_ts == last_ts,
            OptionContract.expiry > today,
        )
        .order_by(OptionContract.expiry, OptionContract.strike, OptionContract.right)
        .limit(limit)
    ).all()
    items = []
    for snap, oc, occ in pairs:
        mid, reason = two_sided_mid(
            None if snap.bid is None else float(snap.bid),
            None if snap.ask is None else float(snap.ask),
        )
        items.append(
            {
                "symbol": occ,
                "kind": "call" if oc.right == "C" else "put",
                "strike": str(oc.strike.normalize()),
                "expiry": oc.expiry.isoformat(),
                "days": (oc.expiry - today).days,
                "mid": None if mid is None else _money(mid),
                "mid_reason": reason,
                "iv": _plausible_iv(snap.iv_vendor),
                "as_of": last_ts.date().isoformat(),
                "source": snap.source,
            }
        )
    return {
        "status": "ok",
        "underlying": symbol,
        "as_of": last_ts.isoformat(),
        "delayed": True,
        "items": items,
    }
