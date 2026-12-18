"""Trade routes: list and record ledger trades (#112).

Trades are append-only in Postgres. A POST inserts one trade. A reversal (POST
.../reverse) appends the opposite row with ``corrects_id``. An edit (PATCH) appends
a reversal and a corrected trade in one transaction. Non-USD trades need an FX rate
and its source. Quantity and money arrive as decimal strings.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from portfolio.cash import CashEntry, cash_balances
from portfolio.ledger import build_ledger
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.db.fx_daily import stored_rate_on
from app.api.db.models_pf import Account, Trade
from app.api.db.models_ref import Instrument, OptionContract
from app.api.db.pf_loader import instrument_terms, load_manual_cash
from app.api.deps import DecimalStr, SessionDep, dec, iso, money, not_found
from app.api.integrity import log_change

router = APIRouter(prefix="/api/trades", tags=["trades"])


class OptionIn(BaseModel):
    """The contract fields the entry form sends for an option booking (TRD, options).

    They must match the stored contract (``ref.option_contracts``) for the instrument.
    ``fee_per_contract`` is charged per contract: the booked fee is that times the
    contracts, and the server does the arithmetic.
    """

    underlying: str = Field(min_length=1, max_length=32)
    right: Literal["call", "put"]
    strike: DecimalStr
    expiry: dt.date
    style: Literal["American", "European"]
    multiplier: int = 100
    fee_per_contract: DecimalStr = "0.65"


class TradeIn(BaseModel):
    account: str = Field(min_length=1)
    instrument_id: int
    side: Literal["buy", "sell", "sell_short", "buy_to_cover"]
    quantity: DecimalStr
    price: DecimalStr
    # None means 0 for a security, and fee_per_contract x contracts for an option.
    fees: DecimalStr | None = None
    option: OptionIn | None = None
    currency: str = Field(default="USD", min_length=3, max_length=3)
    trade_date: dt.date
    settle_date: dt.date | None = None
    fx_to_usd: DecimalStr | None = None
    fx_usd: DecimalStr | None = None
    fx_source: str | None = None
    note: str | None = None


def _value_usd(t: Trade, multiplier: Decimal) -> str | None:
    """Gross trade value in USD: quantity x price x multiplier x FX. None without FX."""
    fx = Decimal(1) if t.currency == "USD" else t.fx_to_usd
    if fx is None:
        return None
    return money(t.quantity * t.price * multiplier * fx)


def _trade_json(
    t: Trade,
    account_name: str,
    symbol: str | None = None,
    name: str | None = None,
    multiplier: Decimal = Decimal(1),
) -> dict:
    # A USD trade carries no stored rate: its FX to USD is 1 by definition.
    usd = t.currency == "USD"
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
        "fx_to_usd": "1.00" if usd else money(t.fx_to_usd),
        "fx_source": "identity" if usd else t.fx_source,
        "value_usd": _value_usd(t, multiplier),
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
    terms = instrument_terms(session, set(ids))
    return {
        "status": "ok",
        "items": [
            _trade_json(
                t,
                acct.name,
                *names.get(t.instrument_id, (None, None)),
                multiplier=terms.get(t.instrument_id, ("", Decimal(1)))[1],
            )
            for t in rows
        ],
    }


SUPPORTED_KINDS = frozenset({"equity", "etf", "bond", "fx_pair", "cash", "option"})
"""Instrument kinds the entry form may book. Metals have no kind in ``ref.instruments``
(its CHECK constraint lists the six kinds above), so they cannot be booked yet."""

HYPOTHETICAL_ID = 2**62  # preview only: never stored, outside any real trade id


def _check_contract(session, instrument: Instrument, body: TradeIn) -> Decimal | None:
    """Validate an option booking against its stored contract. Returns the fee override.

    A non-option instrument must not carry option fields. An option instrument must
    have a stored contract, and any option fields sent must match it. Quantity is a
    whole number of contracts.
    """
    if instrument.kind != "option":
        if body.option is not None:
            raise HTTPException(
                422, {"code": "not_an_option", "detail": "option fields on a security"}
            )
        return None
    contract = session.get(OptionContract, instrument.id)
    if contract is None:
        raise HTTPException(
            422,
            {
                "code": "unknown_contract",
                "detail": f"no option contract stored for instrument {instrument.id}",
            },
        )
    quantity = dec(body.quantity)
    if quantity != quantity.to_integral_value() or quantity <= 0:
        raise HTTPException(
            422,
            {"code": "bad_contracts", "detail": "option quantity is whole contracts"},
        )
    if body.option is None:
        raise HTTPException(
            422, {"code": "missing_contract", "detail": "option fields are required"}
        )
    o = body.option
    underlying = session.get(Instrument, contract.underlying_instrument_id)
    mismatches = []
    if (
        underlying is None
        or o.underlying.upper() != (underlying.display_symbol or "").upper()
    ):
        mismatches.append("underlying")
    if {"C": "call", "P": "put"}[contract.right] != o.right:
        mismatches.append("right")
    if dec(o.strike) != dec(contract.strike):
        mismatches.append("strike")
    if o.expiry != contract.expiry:
        mismatches.append("expiry")
    if o.style != contract.style:
        mismatches.append("style")
    if o.multiplier != contract.multiplier:
        mismatches.append("multiplier")
    if mismatches:
        raise HTTPException(
            422,
            {
                "code": "contract_mismatch",
                "detail": "does not match the stored contract: "
                + ", ".join(mismatches),
                "fields": {k: "does not match the contract" for k in mismatches},
            },
        )
    return dec(o.fee_per_contract) * quantity


def _prepare(session, body: TradeIn) -> tuple[Account, Instrument, dict]:
    """Validate a booking and resolve its FX. Writes nothing.

    Returns the account, the instrument and the Trade field values. Non-USD FX is
    never guessed: it is either the caller's ``fx_usd`` (recorded as an override with
    the trade date), or the stored FRED rate for exactly the trade date.
    """
    acct = session.scalar(select(Account).where(Account.name == body.account))
    if acct is None:
        raise not_found(f"account {body.account}")
    instrument = session.get(Instrument, body.instrument_id)
    if instrument is None:
        raise not_found(f"instrument {body.instrument_id}")
    if instrument.kind not in SUPPORTED_KINDS:
        raise HTTPException(
            422,
            {
                "code": "unsupported_kind",
                "detail": f"the entry form cannot book kind {instrument.kind!r}",
            },
        )
    quantity, price = dec(body.quantity), dec(body.price)
    fee_override = _check_contract(session, instrument, body)
    if fee_override is not None:
        fees = fee_override
    else:
        fees = dec(body.fees) if body.fees is not None else Decimal(0)
    if quantity <= 0 or price < 0 or fees < 0:
        raise HTTPException(
            422, {"code": "bad_amount", "detail": "quantity > 0, price and fees >= 0"}
        )
    if body.settle_date and body.settle_date < body.trade_date:
        raise HTTPException(
            422, {"code": "bad_dates", "detail": "settle_date before trade_date"}
        )
    currency = body.currency.upper()
    given = [v for v in (body.fx_usd, body.fx_to_usd) if v is not None]
    if len({dec(v) for v in given}) > 1:
        raise HTTPException(
            422, {"code": "bad_fx", "detail": "fx_usd and fx_to_usd disagree"}
        )
    fx = dec(given[0]) if given else None
    fx_source: str | None = None
    if currency == "USD":
        if fx is not None and fx != 1:
            raise HTTPException(
                422, {"code": "bad_fx", "detail": "USD trades carry FX 1"}
            )
        fx = None
    else:
        stored = stored_rate_on(session, currency, body.trade_date)
        if fx is None:
            if stored is None:
                raise HTTPException(
                    422,
                    {
                        "code": "fx_required",
                        "detail": (
                            f"no stored {currency}/USD rate for {body.trade_date}:"
                            " enter fx_usd"
                        ),
                    },
                )
            fx = stored.rate
            fx_source = f"{stored.source} {stored.rate_date.isoformat()}"
        elif fx <= 0:
            raise HTTPException(
                422, {"code": "fx_required", "detail": "fx_usd must be positive"}
            )
        elif body.fx_source:
            fx_source = body.fx_source
        elif stored is not None and stored.rate == fx:
            fx_source = f"{stored.source} {stored.rate_date.isoformat()}"
        else:
            fx_source = f"manual override {body.trade_date.isoformat()}"
    fields = {
        "quantity": quantity,
        "price": price,
        "fees": fees,
        "currency": currency,
        "fx_to_usd": fx,
        "fx_source": fx_source,
    }
    return acct, instrument, fields


def book_trade(
    session, body: TradeIn, *, actor: str = "user", reason: str | None = None
) -> tuple[Trade, str]:
    """Insert one trade and its integrity-log row. Flushes, does not commit.

    The ordinary write path: also used by AI draft approval (#156), which passes
    ``actor="ai_draft"`` and ``reason="draft:<id>"`` so the row traces to its draft.
    """
    acct, instrument, f = _prepare(session, body)
    trade = Trade(
        account_id=acct.id,
        instrument_id=instrument.id,
        side=body.side,
        quantity=f["quantity"],
        price=f["price"],
        currency=f["currency"],
        fees=f["fees"],
        trade_date=body.trade_date,
        settle_date=body.settle_date,
        fx_to_usd=f["fx_to_usd"],
        fx_source=f["fx_source"],
        note=body.note,
    )
    session.add(trade)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            409, {"code": "constraint", "detail": str(exc.orig)[:300]}
        ) from exc
    log_change(
        session,
        actor=actor,
        action="trade.book",
        entity="trade",
        entity_id=trade.id,
        before=None,
        after=_trade_json(trade, acct.name),
        reason=reason,
    )
    return trade, acct.name


@router.post("", status_code=201)
def create_trade(body: TradeIn, session: SessionDep) -> dict:
    trade, acct_name = book_trade(session, body)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            409, {"code": "constraint", "detail": str(exc.orig)[:300]}
        ) from exc
    session.refresh(trade)
    inst = session.get(Instrument, trade.instrument_id)
    if inst is not None and inst.kind == "option":
        from app.api.option_marks import ensure_option_snapshot_and_mark

        ensure_option_snapshot_and_mark(session, trade.instrument_id)
    return {"status": "ok", "item": _trade_json(trade, acct_name)}


def _money_map(values: dict[str, Decimal]) -> dict[str, str]:
    return {k: money(v) for k, v in sorted(values.items())}


def account_cash(manual: list[CashEntry], derived, account: str) -> dict[str, Decimal]:
    """Native cash per currency for one account: manual rows and trade cash.

    The same balance the book shows (``cash_balances``), so the preview's cash
    matches the header. Trade cash alone leaves out deposits and withdrawals.
    """
    return {
        b.currency: b.balance
        for b in cash_balances(manual, derived)
        if b.account == account
    }


@router.post("/preview")
def preview_trade(body: TradeIn, session: SessionDep) -> dict:
    """What the position and cash would be after booking ``body``. Writes nothing.

    Runs the ledger over the stored events plus this trade as an extra event, so the
    numbers match what the book would show. Cash is native per currency, from the
    ledger's own cash flows (no FX is applied to cash in this preview).
    """
    from portfolio.ledger import LedgerError
    from portfolio.ledger import Trade as LedgerTrade

    from app.api.db.pf_loader import LoaderError, instrument_terms, load_events

    acct, instrument, f = _prepare(session, body)
    try:
        events = load_events(session, acct.id)
        before = build_ledger(events)
        # Same multiplier and cash kind as the loader: the preview matches the booking.
        kind, mult = instrument_terms(session, {instrument.id})[instrument.id]
        hypothetical = LedgerTrade(
            id=HYPOTHETICAL_ID,
            account=acct.name,
            instrument=str(instrument.id),
            side=body.side,
            quantity=f["quantity"],
            price=f["price"],
            trade_date=body.trade_date,
            currency=f["currency"],
            fx_to_usd=f["fx_to_usd"] or Decimal(1),
            fees=f["fees"],
            multiplier=mult,
            cash_kind="option_premium" if kind == "option" else "trade",
        )
        after = build_ledger([*events, hypothetical])
    except (LoaderError, LedgerError) as exc:
        raise HTTPException(422, {"code": "ledger", "detail": str(exc)}) from exc

    key = str(instrument.id)

    def position(result) -> dict:
        p = next(
            (
                x
                for x in result.positions
                if x.account == acct.name and x.instrument == key
            ),
            None,
        )
        if p is None:
            return {"quantity": "0", "direction": None, "cost_basis_usd": "0"}
        return {
            "quantity": money(p.quantity),
            "direction": p.direction,
            "cost_basis": money(p.cost_basis),
            "cost_basis_usd": money(p.cost_basis_usd),
            "avg_cost": money(p.avg_cost),
            "avg_cost_usd": money(p.avg_cost_usd),
        }

    manual = load_manual_cash(session, acct.id, acct.name)

    def cash(result) -> dict[str, Decimal]:
        return account_cash(manual, result.cash_flows, acct.name)

    cash_before, cash_after = cash(before), cash(after)
    currencies = set(cash_before) | set(cash_after)
    cash_delta = {
        c: cash_after.get(c, Decimal(0)) - cash_before.get(c, Decimal(0))
        for c in currencies
    }
    return {
        "status": "ok",
        "account": acct.name,
        "instrument_id": instrument.id,
        "position_before": position(before),
        "position_after": position(after),
        "cash_before": _money_map(cash_before),
        "cash_after": _money_map(cash_after),
        "cash_delta": _money_map(cash_delta),
        "fx_to_usd": money(f["fx_to_usd"]),
        "fx_source": f["fx_source"],
        "fx_flags": [],
    }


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


def _write_reversal(
    session, original: Trade, trade_date: dt.date, note: str | None, reason: str | None
) -> Trade:
    """Append the opposite of ``original`` and log it. Does not commit."""
    reversal = Trade(
        account_id=original.account_id,
        instrument_id=original.instrument_id,
        side=REVERSE_SIDE[original.side],
        quantity=original.quantity,
        price=original.price,
        currency=original.currency,
        fees=original.fees,
        trade_date=trade_date,
        settle_date=None,
        fx_to_usd=original.fx_to_usd,
        fx_source=original.fx_source,
        note=note or f"reversal of trade {original.id}",
        corrects_id=original.id,
    )
    session.add(reversal)
    session.flush()
    log_change(
        session,
        actor="user",
        action="trade.reverse",
        entity="trade",
        entity_id=reversal.id,
        before=_trade_json(original, original_account_name(session, original)),
        after=_trade_json(reversal, original_account_name(session, reversal)),
        reason=reason or f"reversal of trade {original.id}",
    )
    return reversal


def _reversed_by(session, trade_id: int) -> int | None:
    return session.scalar(select(Trade.id).where(Trade.corrects_id == trade_id))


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
    already = _reversed_by(session, trade_id)
    if already is not None:
        raise HTTPException(
            409, {"code": "already_reversed", "detail": f"reversed by trade {already}"}
        )
    if body.trade_date < original.trade_date:
        raise HTTPException(
            422, {"code": "bad_dates", "detail": "reversal before the original trade"}
        )
    try:
        reversal = _write_reversal(
            session, original, body.trade_date, body.note, reason=None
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


class EditIn(BaseModel):
    """Corrected fields. Omitted fields keep the original value.

    ``settle_date`` and ``note`` may be sent as null to clear them.
    """

    quantity: DecimalStr | None = None
    price: DecimalStr | None = None
    fees: DecimalStr | None = None
    trade_date: dt.date | None = None
    settle_date: dt.date | None = None
    note: str | None = None


@router.patch("/{trade_id}")
def edit_trade(trade_id: int, body: EditIn, session: SessionDep) -> dict:
    """Edit a trade: append its reversal and a corrected trade in one transaction.

    Both rows are logged with reason ``edit of trade N``. The corrected trade is a
    fresh ledger row, so it can be edited or reversed later. Reversal rows and
    trades that are already reversed cannot be edited (409).
    """
    original = session.get(Trade, trade_id)
    if original is None:
        raise not_found(f"trade {trade_id}")
    if original.corrects_id is not None:
        raise HTTPException(
            409, {"code": "is_reversal", "detail": "reversal rows cannot be edited"}
        )
    already = _reversed_by(session, trade_id)
    if already is not None:
        raise HTTPException(
            409,
            {"code": "already_reversed", "detail": f"reversed by trade {already}"},
        )
    fields = body.model_fields_set
    quantity = dec(body.quantity) if body.quantity is not None else original.quantity
    price = dec(body.price) if body.price is not None else original.price
    fees = dec(body.fees) if body.fees is not None else original.fees
    trade_date = body.trade_date or original.trade_date
    settle_date = body.settle_date if "settle_date" in fields else original.settle_date
    note = body.note if "note" in fields else original.note
    if quantity <= 0 or price < 0 or fees < 0:
        raise HTTPException(
            422, {"code": "bad_amount", "detail": "quantity > 0, price and fees >= 0"}
        )
    if settle_date and settle_date < trade_date:
        raise HTTPException(
            422, {"code": "bad_dates", "detail": "settle_date before trade_date"}
        )
    reason = f"edit of trade {trade_id}"
    try:
        _write_reversal(
            session,
            original,
            trade_date=original.trade_date,
            note=f"reversal of trade {trade_id}",
            reason=reason,
        )
        corrected = Trade(
            account_id=original.account_id,
            instrument_id=original.instrument_id,
            side=original.side,
            quantity=quantity,
            price=price,
            currency=original.currency,
            fees=fees,
            trade_date=trade_date,
            settle_date=settle_date,
            fx_to_usd=original.fx_to_usd,
            fx_source=original.fx_source,
            note=note,
        )
        session.add(corrected)
        session.flush()
        acct_name = original_account_name(session, original)
        log_change(
            session,
            actor="user",
            action="trade.edit",
            entity="trade",
            entity_id=corrected.id,
            before=_trade_json(original, acct_name),
            after=_trade_json(corrected, acct_name),
            reason=reason,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            409, {"code": "constraint", "detail": str(exc.orig)[:300]}
        ) from exc
    session.refresh(corrected)
    return {"status": "ok", "item": _trade_json(corrected, acct_name)}
