"""Portfolio read routes: accounts and the ledger overview (#112).

The overview replays stored trades and corporate actions through
``portfolio.ledger`` (#99, #100, #261). Market values need a mark. A position
without one reports ``unavailable`` for its value and does not show zero.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter
from platform_data.result import Err
from portfolio.ledger import build_ledger
from sqlalchemy import select

from app.api.db.fx_daily import fx_to_usd
from app.api.db.models_market import Mark
from app.api.db.models_pf import Account
from app.api.db.pf_loader import LoaderError, load_events
from app.api.deps import SessionDep, money, not_found, unavailable

router = APIRouter(prefix="/api/pf", tags=["portfolio"])


@router.get("/accounts")
def accounts(session: SessionDep) -> dict:
    rows = session.scalars(select(Account).order_by(Account.id)).all()
    return {
        "status": "ok",
        "items": [
            {
                "id": a.id,
                "name": a.name,
                "base_currency": a.base_currency,
                "broker_label": a.broker_label,
                "is_active": a.is_active,
            }
            for a in rows
        ],
    }


@router.get("/overview")
def overview(session: SessionDep, account: str = "MAIN") -> dict:
    acct = session.scalar(select(Account).where(Account.name == account))
    if acct is None:
        raise not_found(f"account {account}")
    try:
        events = load_events(session, acct.id)
    except LoaderError as exc:
        return unavailable(str(exc))
    ledger = build_ledger(events)

    instrument_ids = [int(p.instrument) for p in ledger.positions]
    latest: dict[int, Mark] = {}
    if instrument_ids:
        marks = session.scalars(
            select(Mark)
            .where(Mark.instrument_id.in_(instrument_ids))
            .order_by(Mark.instrument_id, Mark.mark_date.desc(), Mark.id.desc())
        ).all()
        for m in marks:
            latest.setdefault(m.instrument_id, m)

    items = []
    for p in ledger.positions:
        sign = Decimal(1) if p.direction == "long" else Decimal(-1)
        mark = latest.get(int(p.instrument))
        row = {
            "instrument_id": int(p.instrument),
            "direction": p.direction,
            "quantity": money(p.quantity),
            "currency": p.currency,
            "cost_basis": money(p.cost_basis),
            "cost_basis_usd": money(p.cost_basis_usd),
            "avg_cost": money(p.avg_cost),
            "avg_cost_usd": money(p.avg_cost_usd),
        }
        if mark is None:
            row["mark"] = unavailable("no mark stored for this instrument")
            row["market_value_usd"] = unavailable("no mark stored for this instrument")
            row["unrealized_usd"] = unavailable("no mark stored for this instrument")
            items.append(row)
            continue
        mv_native = mark.value * p.quantity
        fx = Decimal(1)
        if mark.currency != "USD":
            rate = fx_to_usd(session, mark.currency, mark.mark_date)
            if isinstance(rate, Err):
                row["mark"] = {
                    "status": "ok",
                    "value": money(mark.value),
                    "currency": mark.currency,
                    "as_of": mark.mark_date.isoformat(),
                    "method": mark.method,
                }
                row["market_value_usd"] = unavailable(rate.error.message)
                row["unrealized_usd"] = unavailable(rate.error.message)
                items.append(row)
                continue
            fx = rate.value.rate
        mv_usd = mv_native * fx
        row["mark"] = {
            "status": "ok",
            "value": money(mark.value),
            "currency": mark.currency,
            "as_of": mark.mark_date.isoformat(),
            "method": mark.method,
            "source": mark.source,
        }
        row["market_value_native"] = money(sign * mv_native)
        row["market_value_usd"] = money(sign * mv_usd)
        row["unrealized_usd"] = money(sign * (mv_usd - p.cost_basis_usd))
        items.append(row)

    return {
        "status": "ok",
        "account": acct.name,
        "realized_usd": money(ledger.realized_usd),
        "realized_native": {k: money(v) for k, v in ledger.realized_native.items()},
        "positions": items,
    }
