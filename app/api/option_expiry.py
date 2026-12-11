"""Option expiry, exercise and cash settlement (TRD, options section).

The rules are pure functions so they can be tested without a database. ``run_expiry``
applies them to the open option positions in the ledger, once per day, from the
``options_expiry`` worker job.

Rules (owner, 2026-12-11, standard conventions):

- Intrinsic value per share: call ``max(S - K, 0)``, put ``max(K - S, 0)``, where S is
  the underlying's stored close on the expiry date. Exactly at the strike is out of the
  money (intrinsic 0).
- Out of the money: expires at zero, one ``option_events`` row (kind ``expire``) and one
  integrity-log row with actor ``system:expiry``.
- In the money, American (equity) option: flagged on the position as "expired ITM,
  exercise or assignment to book". The owner books it. If it is still open on the next
  business day, automatic exercise (long) or assignment (short) is booked when the
  intrinsic value is at least 0.01 per share. Below 0.01 it expires at zero.
- In the money, European (index) option: cash-settled. The expiry row is written and the
  cash ledger is credited (long) or debited (short) with intrinsic x multiplier x
  contracts.

Every write is guarded by the ledger position, which is closed by the write, and by a
check for an existing option event on the same option, so a rerun never expires or
settles a position twice.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.db.fx_daily import stored_rate_on
from app.api.db.models_pf import Account, CashLedgerEntry, OptionEvent
from app.api.db.models_ref import OptionContract
from app.api.integrity import log_change

ACTOR = "system:expiry"
AUTO_EXERCISE_THRESHOLD = Decimal("0.01")
ZERO = Decimal(0)


class Action(StrEnum):
    WAIT = "wait"  # expiry date passed, nothing to write yet (ITM flag only)
    EXPIRE_OTM = "expire_otm"
    EXPIRE_BELOW_THRESHOLD = "expire_below_threshold"
    CASH_SETTLE = "cash_settle"
    AUTO_EXERCISE = "auto_exercise"
    AUTO_ASSIGN = "auto_assign"


def intrinsic(right: str, strike: Decimal, spot: Decimal) -> Decimal:
    """Intrinsic value per share, never negative. ``right`` is ``C`` or ``P``."""
    if right == "C":
        return max(spot - strike, ZERO)
    if right == "P":
        return max(strike - spot, ZERO)
    raise ValueError(f"unknown right {right!r}")


def is_in_the_money(right: str, strike: Decimal, spot: Decimal) -> bool:
    """Strictly in the money: exactly at the strike is out of the money."""
    return intrinsic(right, strike, spot) > ZERO


def next_business_day(day: dt.date) -> dt.date:
    """The next Monday to Friday after ``day``. Exchange holidays are not modelled."""
    nxt = day + dt.timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += dt.timedelta(days=1)
    return nxt


def settlement_action(
    *,
    style: str,
    right: str,
    strike: Decimal,
    spot: Decimal,
    expiry: dt.date,
    today: dt.date,
) -> Action:
    """What the expiry rules do to one open position, given the expiry-date close.

    ``style`` is ``American`` (equity, physically settled) or ``European`` (index,
    cash-settled). ``today`` is the job's date. Nothing is written for ``WAIT``.
    """
    value = intrinsic(right, strike, spot)
    if value == ZERO:
        return Action.EXPIRE_OTM
    if style == "European":
        return Action.CASH_SETTLE
    if today < next_business_day(expiry):
        return Action.WAIT
    if value >= AUTO_EXERCISE_THRESHOLD:
        return (
            Action.AUTO_EXERCISE
        )  # long; a short position is assigned (see run_expiry)
    return Action.EXPIRE_BELOW_THRESHOLD


@dataclass(frozen=True)
class ExpiryCounts:
    examined: int = 0
    expired_otm: int = 0
    expired_below_threshold: int = 0
    cash_settled: int = 0
    auto_exercised: int = 0
    auto_assigned: int = 0
    itm_flagged: int = 0
    unavailable: int = 0

    def as_dict(self) -> dict[str, int]:
        return dict(self.__dict__)


def _close_on(session: Session, instrument_id: int, day: dt.date) -> Decimal | None:
    row = session.execute(
        text(
            "SELECT close FROM market.prices_daily "
            "WHERE instrument_id = :i AND trade_date = :d"
        ),
        {"i": instrument_id, "d": day},
    ).first()
    return None if row is None else Decimal(row[0])


def _already_settled(session: Session, account_id: int, option_id: int) -> bool:
    return (
        session.scalar(
            select(OptionEvent.id).where(
                OptionEvent.account_id == account_id,
                OptionEvent.option_instrument_id == option_id,
            )
        )
        is not None
    )


def _account_id(session: Session, name: str) -> int:
    return session.scalar(select(Account.id).where(Account.name == name))


def _write_option_event(
    session: Session,
    *,
    account_id: int,
    option_id: int,
    kind: str,
    contract: OptionContract,
    quantity: Decimal,
    currency: str,
    fx: Decimal,
    day: dt.date,
) -> OptionEvent:
    ev = OptionEvent(
        account_id=account_id,
        option_instrument_id=option_id,
        underlying_instrument_id=(
            None if kind == "expire" else contract.underlying_instrument_id
        ),
        event_kind=kind,
        option_right=(
            None if kind == "expire" else ("call" if contract.right == "C" else "put")
        ),
        strike=None if kind == "expire" else contract.strike,
        quantity=quantity,
        multiplier=Decimal(contract.multiplier),
        currency=currency,
        fx_to_usd=None if currency == "USD" else fx,
        event_date=day,
    )
    session.add(ev)
    session.flush()
    return ev


def run_expiry(
    session: Session, today: dt.date, ledger_positions: Any = None
) -> ExpiryCounts:
    """Apply the expiry rules to each open option position expired by ``today``.

    ``ledger_positions`` is injectable for tests; by default the ledger is built from
    the stored events. The caller commits.
    """
    from portfolio.ledger import build_ledger

    from app.api.db.pf_loader import load_events

    if ledger_positions is None:
        ledger_positions = build_ledger(load_events(session)).positions
    contracts = {c.instrument_id: c for c in session.scalars(select(OptionContract))}
    counts: dict[str, int] = dict.fromkeys(ExpiryCounts.__dataclass_fields__, 0)
    for pos in ledger_positions:
        contract = contracts.get(int(pos.instrument))
        if contract is None or contract.expiry > today or pos.quantity <= 0:
            continue
        counts["examined"] += 1
        option_id = contract.instrument_id
        account_id = _account_id(session, pos.account)
        if _already_settled(session, account_id, option_id):
            continue  # defensive: the ledger position should already be closed
        spot = _close_on(session, contract.underlying_instrument_id, contract.expiry)
        if spot is None:
            counts["unavailable"] += 1
            continue
        action = settlement_action(
            style=contract.style,
            right=contract.right,
            strike=contract.strike,
            spot=spot,
            expiry=contract.expiry,
            today=today,
        )
        if action is Action.WAIT:
            counts["itm_flagged"] += 1
            continue
        currency = pos.currency
        fx = Decimal(1)
        if currency != "USD":
            stored = stored_rate_on(session, currency, contract.expiry)
            if stored is None:
                counts["unavailable"] += 1  # no FX on the expiry date: never guessed
                continue
            fx = stored.rate
        if action is Action.EXPIRE_OTM:
            counts["expired_otm"] += 1
        elif action is Action.EXPIRE_BELOW_THRESHOLD:
            counts["expired_below_threshold"] += 1
        elif action is Action.CASH_SETTLE:
            counts["cash_settled"] += 1
        else:
            key = "auto_assigned" if pos.direction == "short" else "auto_exercised"
            counts[key] += 1
        value = intrinsic(contract.right, contract.strike, spot)
        _apply(
            session,
            action,
            pos,
            contract,
            option_id,
            account_id,
            value,
            currency,
            fx,
            today,
        )
    return ExpiryCounts(**counts)


def _apply(
    session: Session,
    action: Action,
    pos: Any,
    contract: OptionContract,
    option_id: int,
    account_id: int,
    value: Decimal,
    currency: str,
    fx: Decimal,
    today: dt.date,
) -> None:
    """Write one position's settlement and its single integrity-log row."""
    qty = pos.quantity
    kind = {
        Action.EXPIRE_OTM: "expire",
        Action.EXPIRE_BELOW_THRESHOLD: "expire",
        Action.CASH_SETTLE: "expire",
        Action.AUTO_EXERCISE: "exercise",
    }.get(action)
    if action is Action.AUTO_EXERCISE and pos.direction == "short":
        kind = "assign"
    if kind is None:
        raise ValueError(f"no event for {action}")
    event = _write_option_event(
        session,
        account_id=account_id,
        option_id=option_id,
        kind=kind,
        contract=contract,
        quantity=qty,
        currency=currency,
        fx=fx,
        day=contract.expiry,
    )
    if action is Action.CASH_SETTLE:
        sign = Decimal(1) if pos.direction == "long" else Decimal(-1)
        amount = sign * value * Decimal(contract.multiplier) * qty
        if amount != ZERO:
            session.add(
                CashLedgerEntry(
                    account_id=account_id,
                    currency=currency,
                    amount=amount,
                    kind="expiry",
                    entry_date=today,
                    fx_to_usd=None if currency == "USD" else fx,
                )
            )
    if action is Action.AUTO_EXERCISE:
        logged = "auto_assign" if pos.direction == "short" else "auto_exercise"
    elif action is Action.EXPIRE_OTM:
        logged = "expire"
    elif action is Action.EXPIRE_BELOW_THRESHOLD:
        logged = "expire_below_threshold"
    else:
        logged = "cash_settle"
    log_change(
        session,
        actor=ACTOR,
        action=logged,
        entity="option_event",
        entity_id=event.id,
        before=None,
        after={
            "option_instrument_id": option_id,
            "account_id": account_id,
            "direction": pos.direction,
            "contracts": str(qty),
            "intrinsic_per_share": str(value),
            "expiry": contract.expiry.isoformat(),
        },
        reason=f"expiry {contract.expiry.isoformat()}, settled {today.isoformat()}",
    )


__all__ = [
    "ACTOR",
    "AUTO_EXERCISE_THRESHOLD",
    "Action",
    "ExpiryCounts",
    "intrinsic",
    "is_in_the_money",
    "next_business_day",
    "run_expiry",
    "settlement_action",
]
