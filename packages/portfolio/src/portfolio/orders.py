"""Take-profit and stop-loss orders. Warnings only (D21).

An order records two price levels against a position or a lot. `check` reports
whether a mark price has crossed a level. `evaluate` applies that to the order's
status. Nothing in this module places, sends or routes a trade. A hit is a
warning, and the only thing that changes is the order's status.

Direction:

- Long: take-profit is above the reference cost and fires when the mark rises to
  or above it. Stop-loss is below and fires when the mark falls to or below it.
- Short: take-profit is below and fires when the mark falls to or below it.
  Stop-loss is above and fires when the mark rises to or above it.

Level basis:

- `price`: the take-profit and stop-loss values are absolute prices.
- `pct_from_cost`: the values are positive percentages from the average-cost
  basis (D31). The percentage is applied in the direction that is favourable
  for the position: a long take-profit is cost * (1 + pct/100), and a short
  take-profit is cost * (1 - pct/100). For a short, the cost is the average net
  sale proceeds per unit.

Percentage levels are resolved to absolute prices when the order is created,
and the order keeps them. Later trades that move the average cost do not move
an existing order's levels.

Statuses: `active` moves to `tp_hit` or `sl_hit` on a crossing, or to
`cancelled` on request. Every other status is terminal.

Pure Decimal arithmetic, no I/O.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_EVEN, Decimal

from portfolio.ledger import Position

Q8 = Decimal("0.00000001")
HUNDRED = Decimal(100)

DIRECTIONS = ("long", "short")
LEVEL_BASES = ("price", "pct_from_cost")

ACTIVE = "active"
TP_HIT = "tp_hit"
SL_HIT = "sl_hit"
CANCELLED = "cancelled"
STATUSES = (ACTIVE, TP_HIT, SL_HIT, CANCELLED)


class OrderError(ValueError):
    """An order is invalid, or a transition is not allowed."""


@dataclass(frozen=True)
class Order:
    """A TP/SL warning order linked to a position, optionally to one lot.

    `take_profit` and `stop_loss` hold the values as entered (a price, or a
    percentage for `pct_from_cost`). `tp_price` and `sl_price` hold the absolute
    trigger prices, which `check` uses. Either level may be None, but not both.
    """

    account: str
    instrument: str
    direction: str
    level_basis: str
    take_profit: Decimal | None
    stop_loss: Decimal | None
    tp_price: Decimal | None
    sl_price: Decimal | None
    lot_id: int | None = None
    status: str = ACTIVE
    last_checked_at: dt.datetime | None = None


def _dec(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise OrderError(f"{name} must be a Decimal, got {type(value).__name__}")
    if not value.is_finite():
        raise OrderError(f"{name} must be finite")
    return value


def _positive(value: Decimal, name: str) -> Decimal:
    if value <= 0:
        raise OrderError(f"{name} must be > 0")
    return value


def resolve_levels(
    *,
    direction: str,
    level_basis: str,
    take_profit: Decimal | None,
    stop_loss: Decimal | None,
    avg_cost: Decimal | None = None,
) -> tuple[Decimal | None, Decimal | None]:
    """Validate the inputs and return the absolute (tp_price, sl_price)."""
    if direction not in DIRECTIONS:
        raise OrderError(f"direction must be one of {DIRECTIONS}")
    if level_basis not in LEVEL_BASES:
        raise OrderError(f"level_basis must be one of {LEVEL_BASES}")
    if take_profit is None and stop_loss is None:
        raise OrderError("an order needs a take-profit or a stop-loss level")
    if take_profit is not None:
        take_profit = _positive(_dec(take_profit, "take_profit"), "take_profit")
    if stop_loss is not None:
        stop_loss = _positive(_dec(stop_loss, "stop_loss"), "stop_loss")

    if level_basis == "price":
        tp_price, sl_price = take_profit, stop_loss
    else:
        if avg_cost is None:
            raise OrderError("pct_from_cost needs the average-cost basis")
        avg_cost = _positive(_dec(avg_cost, "avg_cost"), "avg_cost")
        long = direction == "long"

        def price(pct: Decimal, favourable: bool) -> Decimal:
            # favourable=True means the move that helps the position.
            up = favourable == long
            factor = (HUNDRED + pct if up else HUNDRED - pct) / HUNDRED
            value = (avg_cost * factor).quantize(Q8, rounding=ROUND_HALF_EVEN)
            if value <= 0:
                raise OrderError("percentage level gives a non-positive price")
            return value

        tp_price = None if take_profit is None else price(take_profit, True)
        sl_price = None if stop_loss is None else price(stop_loss, False)

    if tp_price is not None and sl_price is not None:
        if direction == "long" and not tp_price > sl_price:
            raise OrderError("long take-profit must be above stop-loss")
        if direction == "short" and not tp_price < sl_price:
            raise OrderError("short take-profit must be below stop-loss")
    return tp_price, sl_price


def create_order(
    *,
    account: str,
    instrument: str,
    direction: str,
    level_basis: str,
    take_profit: Decimal | None = None,
    stop_loss: Decimal | None = None,
    avg_cost: Decimal | None = None,
    lot_id: int | None = None,
) -> Order:
    """Create an active order. `avg_cost` is needed for `pct_from_cost`."""
    tp_price, sl_price = resolve_levels(
        direction=direction,
        level_basis=level_basis,
        take_profit=take_profit,
        stop_loss=stop_loss,
        avg_cost=avg_cost,
    )
    return Order(
        account=account,
        instrument=instrument,
        direction=direction,
        level_basis=level_basis,
        take_profit=take_profit,
        stop_loss=stop_loss,
        tp_price=tp_price,
        sl_price=sl_price,
        lot_id=lot_id,
    )


def order_from_position(
    position: Position,
    *,
    level_basis: str,
    take_profit: Decimal | None = None,
    stop_loss: Decimal | None = None,
    lot_id: int | None = None,
) -> Order:
    """Create an order for an open position, taking its direction and average cost."""
    return create_order(
        account=position.account,
        instrument=position.instrument,
        direction=position.direction,
        level_basis=level_basis,
        take_profit=take_profit,
        stop_loss=stop_loss,
        avg_cost=position.avg_cost if level_basis == "pct_from_cost" else None,
        lot_id=lot_id,
    )


def check(order: Order, mark: Decimal) -> str | None:
    """Return `tp_hit` or `sl_hit` if `mark` crosses a level, else None.

    A mark exactly on a level counts as a hit. This does not change the order.
    """
    mark = _dec(mark, "mark")
    _positive(mark, "mark")
    if order.direction == "long":
        if order.tp_price is not None and mark >= order.tp_price:
            return TP_HIT
        if order.sl_price is not None and mark <= order.sl_price:
            return SL_HIT
    elif order.direction == "short":
        if order.tp_price is not None and mark <= order.tp_price:
            return TP_HIT
        if order.sl_price is not None and mark >= order.sl_price:
            return SL_HIT
    else:
        raise OrderError(f"unknown direction {order.direction!r}")
    return None


def evaluate(order: Order, mark: Decimal, checked_at: dt.datetime) -> Order:
    """Check `mark` and record the result on the order.

    Only an active order can change. A crossing moves it to `tp_hit` or `sl_hit`.
    Every call on an active order sets `last_checked_at`. A terminal order is
    returned unchanged.
    """
    if order.status != ACTIVE:
        return order
    hit = check(order, mark)
    return replace(order, status=hit or ACTIVE, last_checked_at=checked_at)


def cancel(order: Order) -> Order:
    """Cancel an active order. Any other status is terminal and cannot be cancelled."""
    if order.status != ACTIVE:
        raise OrderError(f"cannot cancel an order in status {order.status!r}")
    return replace(order, status=CANCELLED)
