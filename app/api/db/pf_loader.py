"""Map stored pf rows to ``portfolio.ledger`` events (#261).

Read-only. The ledger is pure Decimal logic, so this module only reads rows
and builds events. Instrument keys are ``str(ref.instruments.id)``.

Event ids must be unique across kinds, so each table gets an offset:
trades keep their id, option events add ``OPTION_ID_OFFSET``, and corporate
actions add ``CORPORATE_ACTION_ID_OFFSET``. A stored id is recovered by
subtracting the offset.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from portfolio.cash import CashEntry
from portfolio.instruments import trade_multiplier
from portfolio.ledger import (
    Assign,
    CashDividend,
    Event,
    Expire,
    ReturnOfCapital,
    Split,
    StockDividend,
)
from portfolio.ledger import (
    Trade as LedgerTrade,
)
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.db.models_pf import Account, CorporateAction, OptionEvent, Trade
from app.api.db.models_ref import Instrument, OptionContract

OPTION_ID_OFFSET = 10**12
CORPORATE_ACTION_ID_OFFSET = 2 * 10**12
ONE = Decimal(1)


def instrument_terms(
    session: Session, instrument_ids: set[int]
) -> dict[int, tuple[str, Decimal]]:
    """(kind, trade and mark multiplier) per instrument id. The multiplier comes from
    the one rule in ``portfolio.instruments.trade_multiplier``, used by the loader
    and by revalue."""
    if not instrument_ids:
        return {}
    kinds = dict(
        session.execute(
            select(Instrument.id, Instrument.kind).where(
                Instrument.id.in_(instrument_ids)
            )
        ).all()
    )
    contracts = {
        c.instrument_id: c.multiplier
        for c in session.scalars(
            select(OptionContract).where(
                OptionContract.instrument_id.in_(instrument_ids)
            )
        )
    }
    return {
        iid: (kind, trade_multiplier(kind, contracts.get(iid)))
        for iid, kind in kinds.items()
    }


class LoaderError(ValueError):
    """A stored row cannot be mapped to a ledger event."""


def load_events(session: Session, account_id: int | None = None) -> list[Event]:
    """Return ledger events for every account, or for one account id."""
    accounts = {a.id: a.name for a in session.scalars(select(Account))}
    if account_id is not None:
        accounts = {k: v for k, v in accounts.items() if k == account_id}

    events: list[Event] = []

    trade_q = select(Trade).order_by(Trade.trade_date, Trade.id)
    trades = [t for t in session.scalars(trade_q) if t.account_id in accounts]
    terms = instrument_terms(session, {t.instrument_id for t in trades})
    for t in trades:
        kind, mult = terms.get(t.instrument_id, ("", ONE))
        events.append(
            LedgerTrade(
                id=t.id,
                account=accounts[t.account_id],
                instrument=str(t.instrument_id),
                side=t.side,
                quantity=t.quantity,
                price=t.price,
                trade_date=t.trade_date,
                currency=t.currency,
                fx_to_usd=t.fx_to_usd or ONE,
                fees=t.fees,
                multiplier=mult,
                corrects_id=t.corrects_id,
                cash_kind="option_premium" if kind == "option" else "trade",
            )
        )

    option_q = select(OptionEvent).order_by(OptionEvent.event_date, OptionEvent.id)
    for oe in session.scalars(option_q):
        if oe.account_id not in accounts:
            continue
        ev_id = OPTION_ID_OFFSET + oe.id
        option = str(oe.option_instrument_id)
        if oe.event_kind == "expire":
            events.append(
                Expire(
                    id=ev_id,
                    account=accounts[oe.account_id],
                    instrument=option,
                    quantity=oe.quantity,
                    trade_date=oe.event_date,
                    currency=oe.currency,
                    fx_to_usd=oe.fx_to_usd or ONE,
                    multiplier=oe.multiplier,
                )
            )
        else:
            if oe.underlying_instrument_id is None or oe.strike is None:
                raise LoaderError(f"option event {oe.id}: missing underlying or strike")
            events.append(
                Assign(
                    id=ev_id,
                    account=accounts[oe.account_id],
                    option=option,
                    underlying=str(oe.underlying_instrument_id),
                    right=oe.option_right,
                    quantity=oe.quantity,
                    strike=oe.strike,
                    trade_date=oe.event_date,
                    currency=oe.currency,
                    fx_to_usd=oe.fx_to_usd or ONE,
                    multiplier=oe.multiplier,
                )
            )

    ca_q = select(CorporateAction).order_by(CorporateAction.ex_date, CorporateAction.id)
    for ca in session.scalars(ca_q):
        ev_id = CORPORATE_ACTION_ID_OFFSET + ca.id
        instrument = str(ca.instrument_id)
        currency = ca.currency or "USD"
        fx = ca.fx_to_usd or ONE
        if ca.kind == "split":
            events.append(Split(ev_id, instrument, ca.ratio, ca.ex_date))
        elif ca.kind == "cash_dividend":
            events.append(
                CashDividend(
                    ev_id, instrument, ca.amount, ca.ex_date, currency, ca.pay_date
                )
            )
        elif ca.kind == "return_of_capital":
            events.append(
                ReturnOfCapital(
                    ev_id,
                    instrument,
                    ca.amount,
                    ca.ex_date,
                    currency,
                    ca.pay_date,
                    fx,
                )
            )
        elif ca.kind == "stock_dividend":
            events.append(
                StockDividend(
                    ev_id,
                    instrument,
                    ca.ratio,
                    ca.ex_date,
                    value_per_share=ca.amount,
                    currency=currency,
                    fx_to_usd=fx,
                )
            )
        else:
            # merger and symbol_change have no ledger event yet. Skipping them
            # would silently change the books, so fail loudly.
            raise LoaderError(f"corporate action {ca.id}: {ca.kind} is not loadable")
    return events


# Manual cash rows keep ids clear of trade and corporate action ids (portfolio.cash).
MANUAL_ID_BASE = 1_000_000_000


def load_manual_cash(
    session: Session, account_id: int, name: str, end: dt.date | None = None
) -> list[CashEntry]:
    """Manual cash rows (deposits, withdrawals, fees) up to ``end``.

    Trade and dividend cash come from the events, so rows tied to a trade or a
    corporate action are left out."""
    rows = session.execute(
        text(
            """
            SELECT id, currency, amount, kind, entry_date, corrects_id
            FROM pf.cash_ledger
            WHERE account_id = :a AND entry_date <= :end
              AND trade_id IS NULL AND corporate_action_id IS NULL
            ORDER BY entry_date, id
            """
        ),
        {"a": account_id, "end": end or dt.date.max},
    ).all()
    return [
        CashEntry(
            id=MANUAL_ID_BASE + int(r.id),
            account=name,
            currency=str(r.currency).strip(),
            amount=Decimal(r.amount),
            kind=r.kind,
            entry_date=r.entry_date,
            corrects_id=(
                MANUAL_ID_BASE + int(r.corrects_id)
                if r.corrects_id is not None
                else None
            ),
        )
        for r in rows
    ]
