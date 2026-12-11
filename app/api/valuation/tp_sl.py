"""Intraday TP/SL paper close (TRD, D52).

TP and SL are paper levels inside the terminal. A hit closes the paper position at the
level price. There is no broker linkage and nothing is executed.

Rule: scan the stored quotes for the instrument that were recorded after the order's
booking time, in time order. The first quote that crosses a level is the hit. A level
equal to the quote counts as a hit. If one quote crosses both levels, the SL is taken
(the conservative case). The hit time is the quote time, and the close price is the
level price.

Direction (the same as ``app.notify.rules.tp_sl``, the daily check this replaces):
- long: TP hit when last >= tp, SL hit when last <= sl.
- short: TP hit when last <= tp, SL hit when last >= sl.

What is closed, and what is only reported as unavailable (nothing is closed):
- long order, USD lot: one closing sell for the remaining lot quantity at the level,
  in one transaction with the order status change and one integrity-log row.
- long order, non-USD lot: the same, in the lot currency. The closing trade carries the
  opening trade's stored ``fx_to_usd`` and ``fx_source``. Nothing is converted here.
- order with no lot: unavailable. No quantity or cost basis is stored, so nothing is
  closed on a guessed quantity.
- short order: unavailable. Closing a short needs a ``buy_to_cover`` trade, and TRD
  permits only buy and sell trades (a conflict for the owner, see the PR body).
- non-USD lot whose opening trade has no stored FX: unavailable.

A non-active order is never touched again, so the check is idempotent.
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
    """The first quote that crosses a level, or None. Equal to a level is a hit."""
    if direction not in ("long", "short"):
        return None
    for q in sorted(quotes, key=lambda q: q.quoted_at):
        if direction == "long":
            sl_hit = sl is not None and q.last <= sl
            tp_hit = tp is not None and q.last >= tp
        else:
            sl_hit = sl is not None and q.last >= sl
            tp_hit = tp is not None and q.last <= tp
        if sl_hit and sl is not None:
            return Hit("sl", sl, q)
        if tp_hit and tp is not None:
            return Hit("tp", tp, q)
    return None


def usd_value(price: Decimal, fx_to_usd: Decimal | None) -> Decimal | None:
    """USD value of a native amount at a stored rate. None when no rate is stored."""
    if fx_to_usd is None:
        return None
    return price * fx_to_usd


@dataclass(frozen=True)
class CloseResult:
    outcome: Literal["closed", "no_hit", "unavailable"]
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
        return CloseResult(
            "unavailable",
            f"{hit.kind.upper()} level reached but the order has no lot: quantity and "
            "cost basis are not stored, nothing closed",
        )
    if order["direction"] != "long":
        return CloseResult(
            "unavailable",
            f"{hit.kind.upper()} level reached on a short order: closing it needs a "
            "buy_to_cover trade, which TRD does not permit; nothing closed",
        )
    lot = (
        session.execute(
            text(
                "SELECT id, direction, currency, opening_trade_id,"
                " open_quantity - closed_quantity AS remaining"
                " FROM pf.lots WHERE id = :lot FOR UPDATE"
            ),
            {"lot": order["lot_id"]},
        )
        .mappings()
        .first()
    )
    if lot is None:
        return CloseResult("unavailable", "lot not found; nothing closed")
    if lot["direction"] != "long":
        return CloseResult("unavailable", "lot is short; nothing closed")
    if lot["remaining"] <= 0:
        return CloseResult("unavailable", "lot already flat; nothing closed")

    fx_to_usd: Decimal | None = None
    fx_source: str | None = None
    if lot["currency"] != "USD":
        opening = (
            session.execute(
                text("SELECT fx_to_usd, fx_source FROM pf.trades WHERE id = :t"),
                {"t": lot["opening_trade_id"]},
            )
            .mappings()
            .first()
        )
        if opening is None or opening["fx_to_usd"] is None or not opening["fx_source"]:
            return CloseResult(
                "unavailable",
                f"non-USD lot {lot['currency']} has no stored fx_to_usd and fx_source "
                "on its opening trade; nothing closed",
            )
        fx_to_usd = opening["fx_to_usd"]
        fx_source = opening["fx_source"]

    kind = hit.kind
    new_status = STATUS[kind]
    quoted_local = hit.quote.quoted_at.astimezone(TZ)
    usd_close = usd_value(hit.level, fx_to_usd)
    fx_note = (
        ""
        if fx_to_usd is None
        else f"; USD {usd_close} at fx {fx_to_usd} ({fx_source})"
    )
    trade = Trade(
        account_id=order["account_id"],
        instrument_id=order["instrument_id"],
        side="sell",
        quantity=lot["remaining"],
        price=hit.level,
        currency=lot["currency"],
        fees=Decimal(0),
        fx_to_usd=fx_to_usd,
        fx_source=fx_source,
        trade_date=quoted_local.date(),
        note=(
            f"{kind.upper()} hit on order {order['id']}: paper close at level "
            f"{hit.level} {lot['currency']}; quote {hit.quote.last} at "
            f"{hit.quote.quoted_at.isoformat()} ({hit.quote.source}){fx_note}"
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
    after: dict[str, object] = {
        "status": new_status,
        "close_trade_id": trade.id,
        "close_price": str(hit.level),
        "currency": lot["currency"],
        "quote_last": str(hit.quote.last),
        "quoted_at": hit.quote.quoted_at.isoformat(),
        "source": hit.quote.source,
        "quantity": str(lot["remaining"]),
    }
    if fx_to_usd is not None:
        after["fx_to_usd"] = str(fx_to_usd)
        after["fx_source"] = fx_source
        after["close_price_usd"] = str(usd_close)
    log_change(
        session,
        actor=ACTOR,
        action=f"{kind}_hit",
        entity="order",
        entity_id=order["id"],
        before={"status": "active", "lot_id": lot["id"], "level": str(hit.level)},
        after=after,
        reason=reason,
    )
    return CloseResult("closed", reason, kind, trade.id)


def check_active_orders(session: Session) -> dict[str, int]:
    """close_on_hit for every active order with a level. Commits each one."""
    counts = {"orders": 0, "tp_hit": 0, "sl_hit": 0, "no_hit": 0, "unavailable": 0}
    ids = (
        session.execute(
            text(
                "SELECT id FROM pf.orders"
                " WHERE status = 'active'"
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
        elif result.outcome == "unavailable":
            counts["unavailable"] += 1
        else:
            counts["no_hit"] += 1
    return counts
