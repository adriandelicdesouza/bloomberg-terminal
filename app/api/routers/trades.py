"""Trade routes: list and record ledger trades (#112).

Trades are append-only in Postgres. A POST inserts one trade; corrections go
through ``corrects_id`` in a later change. Non-USD trades need an FX rate and
its source. Quantity and money arrive as decimal strings.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.db.models_pf import Account, Trade
from app.api.db.models_ref import Instrument
from app.api.deps import DecimalStr, SessionDep, dec, iso, money, not_found
from app.api.integrity import log_change

router = APIRouter(prefix="/api/trades", tags=["trades"])


class TradeIn(BaseModel):
    account: str = Field(min_length=1)
    instrument_id: int
    side: Literal["buy", "sell", "sell_short", "buy_to_cover"]
    quantity: DecimalStr
    price: DecimalStr
    fees: DecimalStr = "0"
    currency: str = Field(default="USD", min_length=3, max_length=3)
    trade_date: dt.date
    settle_date: dt.date | None = None
    fx_to_usd: DecimalStr | None = None
    fx_source: str | None = None
    note: str | None = None


def _trade_json(
    t: Trade, account_name: str, symbol: str | None = None, name: str | None = None
) -> dict:
    return {
        "id": t.id,
        "account": account_name,
        "instrument_id": t.instrument_id,
        "display_symbol": symbol,
        "name": name,
        "side": t.side,
        "quantity": money(t.quantity),
        "price": money(t.price),
        "fees": money(t.fees),
        "currency": t.currency,
        "trade_date": iso(t.trade_date),
        "settle_date": iso(t.settle_date),
        "fx_to_usd": money(t.fx_to_usd),
        "fx_source": t.fx_source,
        "note": t.note,
    }


@router.get("")
def list_trades(session: SessionDep, account: str = "MAIN", limit: int = 200) -> dict:
    acct = session.scalar(select(Account).where(Account.name == account))
    if acct is None:
        raise not_found(f"account {account}")
    rows = session.scalars(
        select(Trade)
        .where(Trade.account_id == acct.id)
        .order_by(Trade.trade_date, Trade.id)
        .limit(min(max(limit, 1), 1000))
    ).all()
    ids = list({t.instrument_id for t in rows})
    found = (
        session.scalars(select(Instrument).where(Instrument.id.in_(ids))).all()
        if ids
        else []
    )
    names = {i.id: (i.display_symbol, i.name) for i in found}
    return {
        "status": "ok",
        "items": [
            _trade_json(t, acct.name, *names.get(t.instrument_id, (None, None)))
            for t in rows
        ],
    }


@router.post("", status_code=201)
def create_trade(body: TradeIn, session: SessionDep) -> dict:
    acct = session.scalar(select(Account).where(Account.name == body.account))
    if acct is None:
        raise not_found(f"account {body.account}")
    from app.api.db.models_ref import Instrument

    if session.get(Instrument, body.instrument_id) is None:
        raise not_found(f"instrument {body.instrument_id}")
    quantity, price, fees = dec(body.quantity), dec(body.price), dec(body.fees)
    if quantity <= 0 or price < 0 or fees < 0:
        raise HTTPException(
            422, {"code": "bad_amount", "detail": "quantity > 0, price and fees >= 0"}
        )
    if body.settle_date and body.settle_date < body.trade_date:
        raise HTTPException(
            422, {"code": "bad_dates", "detail": "settle_date before trade_date"}
        )
    currency = body.currency.upper()
    fx = dec(body.fx_to_usd) if body.fx_to_usd is not None else None
    if currency == "USD":
        if fx is not None and fx != 1:
            raise HTTPException(
                422, {"code": "bad_fx", "detail": "USD trades carry FX 1"}
            )
        fx = None
    elif fx is None or fx <= 0 or not body.fx_source:
        raise HTTPException(
            422,
            {
                "code": "fx_required",
                "detail": f"{currency} trades need fx_to_usd and fx_source",
            },
        )
    trade = Trade(
        account_id=acct.id,
        instrument_id=body.instrument_id,
        side=body.side,
        quantity=quantity,
        price=price,
        currency=currency,
        fees=fees,
        trade_date=body.trade_date,
        settle_date=body.settle_date,
        fx_to_usd=fx,
        fx_source=body.fx_source if currency != "USD" else None,
        note=body.note,
    )
    session.add(trade)
    try:
        session.flush()
        log_change(
            session,
            actor="user",
            action="trade.book",
            entity="trade",
            entity_id=trade.id,
            before=None,
            after=_trade_json(trade, acct.name),
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            409, {"code": "constraint", "detail": str(exc.orig)[:300]}
        ) from exc
    session.refresh(trade)
    return {"status": "ok", "item": _trade_json(trade, acct.name)}


def original_account_name(session, trade: Trade) -> str:
    return session.get(Account, trade.account_id).name


REVERSE_SIDE = {
    "buy": "sell",
    "sell": "buy",
    "sell_short": "buy_to_cover",
    "buy_to_cover": "sell_short",
}


class ReverseIn(BaseModel):
    trade_date: dt.date
    note: str | None = None


@router.post("/{trade_id}/reverse", status_code=201)
def reverse_trade(trade_id: int, body: ReverseIn, session: SessionDep) -> dict:
    """Correct a trade by appending its opposite (trades are append-only).

    The new row carries ``corrects_id`` and the original quantity, price, fees
    and FX. Reversing the same trade twice is refused with 409.
    """
    original = session.get(Trade, trade_id)
    if original is None:
        raise not_found(f"trade {trade_id}")
    if original.corrects_id is not None:
        raise HTTPException(
            422, {"code": "is_reversal", "detail": "reverse the original trade instead"}
        )
    already = session.scalar(select(Trade.id).where(Trade.corrects_id == trade_id))
    if already is not None:
        raise HTTPException(
            409, {"code": "already_reversed", "detail": f"reversed by trade {already}"}
        )
    if body.trade_date < original.trade_date:
        raise HTTPException(
            422, {"code": "bad_dates", "detail": "reversal before the original trade"}
        )
    reversal = Trade(
        account_id=original.account_id,
        instrument_id=original.instrument_id,
        side=REVERSE_SIDE[original.side],
        quantity=original.quantity,
        price=original.price,
        currency=original.currency,
        fees=original.fees,
        trade_date=body.trade_date,
        settle_date=None,
        fx_to_usd=original.fx_to_usd,
        fx_source=original.fx_source,
        note=body.note or f"reversal of trade {trade_id}",
        corrects_id=trade_id,
    )
    session.add(reversal)
    try:
        session.flush()
        log_change(
            session,
            actor="user",
            action="trade.reverse",
            entity="trade",
            entity_id=reversal.id,
            before=_trade_json(original, original_account_name(session, original)),
            after=_trade_json(reversal, original_account_name(session, reversal)),
            reason=f"reversal of trade {trade_id}",
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            409, {"code": "constraint", "detail": str(exc.orig)[:300]}
        ) from exc
    session.refresh(reversal)
    acct = session.get(Account, original.account_id)
    return {"status": "ok", "item": _trade_json(reversal, acct.name)}
