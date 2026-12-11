"""Intraday TP/SL paper close (TRD, D52).

TP and SL are paper levels inside the terminal. A hit closes the paper position at the
level price. There is no broker linkage and nothing is executed.

Rule (long orders only; short levels are out of scope): scan the stored quotes for the
instrument that were recorded after the order's booking time, in time order. The first
quote with ``last <= sl`` or ``last >= tp`` is the hit. A level equal to the quote
counts as a hit. If one quote crosses both levels, the SL is taken (the conservative
case). The hit time is the quote time, and the close price is the level price.

On a hit, in one transaction: the order moves from ``active`` to ``tp_hit`` or
``sl_hit``, a closing trade for the remaining lot quantity is booked at the level
price, and one integrity-log row records the change. A non-active order is never
touched again, so the check is idempotent. Only USD lots are closed here. A non-USD
lot is reported as skipped until its FX provenance is settled.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.db.models_pf import Trade
from app.api.integrity import log_change

TZ = ZoneInfo("America/Toronto")
ACTOR = "system:tp_sl_check"
STATUS = {"tp": "tp_hit", "sl": "sl_hit"}


@dataclass(frozen=True)
class Quote:
    quoted_at: dt.datetime
    last: Decimal
    source: str


@dataclass(frozen=True)
class Hit:
    kind: Literal["tp", "sl"]
    level: Decimal
    quote: Quote


def first_crossing(
    direction: str,
    tp: Decimal | None,
    sl: Decimal | None,
    quotes: Iterable[Quote],
) -> Hit | None:
    """The first quote that crosses a level, or None. Long orders only."""
    if direction != "long":
        return None
    for q in sorted(quotes, key=lambda q: q.quoted_at):
        if sl is not None and q.last <= sl:
            return Hit("sl", sl, q)
        if tp is not None and q.last >= tp:
            return Hit("tp", tp, q)
    return None


@dataclass(frozen=True)
class CloseResult:
    outcome: Literal["closed", "no_hit", "skipped"]
    detail: str = ""
    kind: str | None = None
    trade_id: int | None = None


def close_on_hit(session: Session, order_id: int) -> CloseResult:
    """Check one active order and close it on a hit. The caller commits."""
    order = (
        session.execute(
            text(
                "SELECT id, account_id, instrument_id, lot_id, direction, tp_price,"
                " sl_price, created_at FROM pf.orders"
                " WHERE id = :id AND status = 'active' FOR UPDATE"
            ),
            {"id": order_id},
        )
        .mappings()
        .first()
    )
    if order is None:
        return CloseResult("no_hit", "not active")
    if order["direction"] != "long":
        return CloseResult("no_hit", "short levels out of scope")
    rows = session.execute(
        text(
            "SELECT quoted_at, last, source FROM market.quote_history"
            " WHERE instrument_id = :iid AND quoted_at > :booked"
            " ORDER BY quoted_at, id"
        ),
        {"iid": order["instrument_id"], "booked": order["created_at"]},
    ).all()
    quotes = [Quote(r[0], r[1], r[2]) for r in rows]
    hit = first_crossing(
        order["direction"], order["tp_price"], order["sl_price"], quotes
    )
    if hit is None:
        return CloseResult("no_hit")
    if order["lot_id"] is None:
        return CloseResult("skipped", "order has no lot")
    lot = (
        session.execute(
            text(
                "SELECT id, currency, open_quantity - closed_quantity AS remaining"
                " FROM pf.lots WHERE id = :lot FOR UPDATE"
            ),
            {"lot": order["lot_id"]},
        )
        .mappings()
        .first()
    )
    if lot is None:
        return CloseResult("skipped", "lot not found")
    if lot["remaining"] <= 0:
        return CloseResult("skipped", "lot already flat")
    if lot["currency"] != "USD":
        return CloseResult("skipped", f"non-USD lot {lot['currency']} not closed here")

    kind = hit.kind
    new_status = STATUS[kind]
    quoted_local = hit.quote.quoted_at.astimezone(TZ)
    trade = Trade(
        account_id=order["account_id"],
        instrument_id=order["instrument_id"],
        side="sell",
        quantity=lot["remaining"],
        price=hit.level,
        currency="USD",
        fees=Decimal(0),
        trade_date=quoted_local.date(),
        note=(
            f"{kind.upper()} hit on order {order['id']}: paper close at level "
            f"{hit.level}; quote {hit.quote.last} at {hit.quote.quoted_at.isoformat()} "
            f"({hit.quote.source})"
        ),
        close_lot_id=lot["id"],
    )
    session.add(trade)
    session.flush()
    session.execute(
        text("UPDATE pf.orders SET status = :s WHERE id = :id AND status = 'active'"),
        {"s": new_status, "id": order["id"]},
    )
    reason = (
        f"{kind.upper()} level {hit.level} reached: quote {hit.quote.last} at "
        f"{hit.quote.quoted_at.isoformat()} ({hit.quote.source})"
    )
    log_change(
        session,
        actor=ACTOR,
        action=f"{kind}_hit",
        entity="order",
        entity_id=order["id"],
        before={"status": "active", "lot_id": lot["id"], "level": str(hit.level)},
        after={
            "status": new_status,
            "close_trade_id": trade.id,
            "close_price": str(hit.level),
            "quote_last": str(hit.quote.last),
            "quoted_at": hit.quote.quoted_at.isoformat(),
            "source": hit.quote.source,
            "quantity": str(lot["remaining"]),
        },
        reason=reason,
    )
    return CloseResult("closed", reason, kind, trade.id)


def check_active_orders(session: Session) -> dict[str, int]:
    """close_on_hit for every active long order with a level and a lot. Commits each."""
    counts = {"orders": 0, "tp_hit": 0, "sl_hit": 0, "no_hit": 0, "skipped": 0}
    ids = (
        session.execute(
            text(
                "SELECT id FROM pf.orders"
                " WHERE status = 'active' AND direction = 'long'"
                " AND lot_id IS NOT NULL"
                " AND (tp_price IS NOT NULL OR sl_price IS NOT NULL) ORDER BY id"
            )
        )
        .scalars()
        .all()
    )
    for order_id in ids:
        counts["orders"] += 1
        result = close_on_hit(session, order_id)
        session.commit()
        if result.outcome == "closed":
            counts[f"{result.kind}_hit"] += 1
        elif result.outcome == "skipped":
            counts["skipped"] += 1
        else:
            counts["no_hit"] += 1
    return counts
