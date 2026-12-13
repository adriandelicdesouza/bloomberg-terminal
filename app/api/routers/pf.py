"""Portfolio read routes: accounts and the ledger overview (#112).

The overview replays stored trades and corporate actions through
``portfolio.ledger`` (#99, #100, #261). Market values need a mark. A position
without one reports ``unavailable`` for its value and does not show zero.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from platform_data.result import Err
from portfolio.ledger import build_ledger
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from app.api.db.fx_daily import fx_to_usd, stored_rate_on
from app.api.db.models_market import Mark
from app.api.db.models_pf import Account, CashLedgerEntry, NavDaily, Target
from app.api.db.pf_loader import LoaderError, instrument_terms, load_events
from app.api.deps import DecimalStr, SessionDep, dec, iso, money, not_found, unavailable
from app.api.integrity import log_change
from app.api.option_marks import (
    ensure_option_snapshot_and_mark,
    mark_option_from_snapshot,
)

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


def _latest_close(session: SessionDep, instrument_id: int) -> SimpleNamespace | None:
    today = dt.datetime.now(ZoneInfo("America/Toronto")).date()
    px = session.execute(
        text(
            "SELECT trade_date, close, currency, source FROM market.prices_daily "
            "WHERE instrument_id = :i AND trade_date <= :d "
            "ORDER BY trade_date DESC LIMIT 1"
        ),
        {"i": instrument_id, "d": today},
    ).first()
    if px is None:
        return None
    return SimpleNamespace(
        value=Decimal(px.close),
        currency=px.currency,
        mark_date=px.trade_date,
        method="close",
        source=px.source,
    )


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
    terms = instrument_terms(session, set(instrument_ids))
    latest: dict[int, SimpleNamespace] = {}
    if instrument_ids:
        marks = session.scalars(
            select(Mark)
            .where(Mark.instrument_id.in_(instrument_ids))
            .order_by(Mark.instrument_id, Mark.mark_date.desc(), Mark.id.desc())
        ).all()
        for m in marks:
            if m.instrument_id not in latest:
                latest[m.instrument_id] = SimpleNamespace(
                    value=m.value,
                    currency=m.currency,
                    mark_date=m.mark_date,
                    method=m.method,
                    source=m.source,
                )

    items = []
    for p in ledger.positions:
        iid = int(p.instrument)
        kind, mult = terms.get(iid, ("", Decimal(1)))
        sign = Decimal(1) if p.direction == "long" else Decimal(-1)
        mark = latest.get(iid)
        if mark is None:
            if kind == "option":
                mark = mark_option_from_snapshot(session, iid)
                if mark is None and ensure_option_snapshot_and_mark(session, iid):
                    mark = mark_option_from_snapshot(session, iid)
            else:
                # No stored mark: use the latest daily close (the NAV revalue's price).
                # The close keeps its own date and source.
                mark = _latest_close(session, iid)
        row = {
            "instrument_id": iid,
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
        mv_native = mark.value * p.quantity * mult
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


class TargetIn(BaseModel):
    # Target weight as a decimal string in [0, 1]. Null or "0" removes the target.
    value: DecimalStr | None = None


@router.put("/targets/{ticker}")
def set_target(
    ticker: str, body: TargetIn, session: SessionDep, account: str = "MAIN"
) -> dict:
    """Set or clear a per-ticker target weight (legacy PUT /api/pf/targets).

    Stored as a ``custom`` target group keyed by the ticker, the same row the
    Postgres target table uses for any group. Write route: token or trusted LAN.
    """
    acct = session.scalar(select(Account).where(Account.name == account))
    if acct is None:
        raise not_found(f"account {account}")
    key = ticker.strip().upper()
    if not key:
        raise HTTPException(422, {"code": "bad_ticker", "detail": "ticker required"})
    row = session.scalar(
        select(Target).where(
            Target.account_id == acct.id,
            Target.group_kind == "custom",
            Target.group_key == key,
        )
    )
    raw = body.value
    if raw is None or dec(raw) == 0:
        if row is not None:
            session.delete(row)
            session.commit()
        return {"status": "ok", "ticker": key, "target_weight": None}
    weight = dec(raw)
    if weight < 0 or weight > 1:
        raise HTTPException(
            422, {"code": "bad_weight", "detail": "target weight must be in [0, 1]"}
        )
    if row is None:
        row = Target(
            account_id=acct.id,
            group_kind="custom",
            group_key=key,
            target_weight=weight,
        )
        session.add(row)
    else:
        row.target_weight = weight
    session.commit()
    return {"status": "ok", "ticker": key, "target_weight": money(weight)}


@router.get("/nav-history")
def nav_history(session: SessionDep, account: str = "MAIN", limit: int = 365) -> dict:
    """Stored end-of-day NAV rows, oldest first. Empty means unavailable, not zero."""
    acct = session.scalar(select(Account).where(Account.name == account))
    if acct is None:
        raise not_found(f"account {account}")
    rows = session.scalars(
        select(NavDaily)
        .where(NavDaily.account_id == acct.id)
        .order_by(NavDaily.as_of_date.desc())
        .limit(min(max(limit, 1), 3650))
    ).all()
    if not rows:
        return unavailable("no NAV rows stored for this account")
    rows = sorted(rows, key=lambda r: r.as_of_date)
    return {
        "status": "ok",
        "account": acct.name,
        "items": [
            {
                "as_of_date": r.as_of_date.isoformat(),
                "nav_usd": money(r.nav_usd),
                "day_pnl_usd": money(r.day_pnl_usd),
                "total_pnl_usd": money(r.total_pnl_usd),
                "cash_by_currency": r.cash_by_currency or {},
                # Computed from the ledger and stored marks (#498).
                "source": "computed: ledger and stored marks",
                "written_at": r.written_at.isoformat() if r.written_at else None,
            }
            for r in rows
        ],
    }


MANUAL_CASH_KINDS = (
    "deposit",
    "withdrawal",
    "fee",
    "coupon",
    "interest",
    "fx_conversion",
)


class CashEntryIn(BaseModel):
    account: str = "MAIN"
    currency: str = Field(default="USD", min_length=3, max_length=3)
    kind: Literal["deposit", "withdrawal", "fee", "coupon", "interest", "fx_conversion"]
    amount: DecimalStr
    entry_date: dt.date
    fx_usd: DecimalStr | None = None


@router.get("/cash")
def list_cash_entries(
    session: SessionDep, account: str = "MAIN", limit: int = 200
) -> dict:
    """List cash ledger entries for an account."""
    acct = session.scalar(select(Account).where(Account.name == account))
    if acct is None:
        raise not_found(f"account {account}")
    rows = session.scalars(
        select(CashLedgerEntry)
        .where(CashLedgerEntry.account_id == acct.id)
        .order_by(CashLedgerEntry.entry_date.desc(), CashLedgerEntry.id.desc())
        .limit(min(max(limit, 1), 1000))
    ).all()
    return {
        "status": "ok",
        "account": acct.name,
        "items": [
            {
                "id": r.id,
                "currency": r.currency,
                "amount": money(r.amount),
                "kind": r.kind,
                "entry_date": r.entry_date.isoformat(),
                "fx_to_usd": money(r.fx_to_usd) if r.fx_to_usd is not None else None,
                "created_at": iso(r.created_at),
            }
            for r in rows
        ],
    }


@router.post("/cash", status_code=201)
def create_cash_entry(body: CashEntryIn, session: SessionDep) -> dict:
    """Book a manual cash ledger entry."""
    acct = session.scalar(select(Account).where(Account.name == body.account))
    if acct is None:
        raise not_found(f"account {body.account}")
    raw_amt = dec(body.amount)
    if raw_amt == 0:
        raise HTTPException(
            422, {"code": "bad_amount", "detail": "cash amount must be non-zero"}
        )
    if body.kind in ("withdrawal", "fee"):
        signed_amt = -abs(raw_amt)
    elif body.kind in ("deposit", "coupon", "interest"):
        signed_amt = abs(raw_amt)
    else:
        signed_amt = raw_amt

    ccy = body.currency.upper()
    fx: Decimal | None
    if ccy == "USD":
        fx = Decimal(1)
    else:
        fx = dec(body.fx_usd) if body.fx_usd is not None else None
        if fx is None:
            stored = stored_rate_on(session, ccy, body.entry_date)
            if stored is None:
                raise HTTPException(
                    422,
                    {
                        "code": "fx_required",
                        "detail": (
                            f"no stored {ccy}/USD rate for {body.entry_date}: "
                            "enter fx_usd"
                        ),
                    },
                )
            fx = stored.rate
        elif fx <= 0:
            raise HTTPException(
                422, {"code": "fx_required", "detail": "fx_usd must be positive"}
            )

    entry = CashLedgerEntry(
        account_id=acct.id,
        currency=ccy,
        amount=signed_amt,
        kind=body.kind,
        entry_date=body.entry_date,
        fx_to_usd=fx,
    )
    session.add(entry)
    session.flush()
    log_change(
        session,
        actor="ui:trd",
        action="cash.book",
        table_name="pf.cash_ledger",
        row_id=entry.id,
        summary={
            "account": acct.name,
            "kind": body.kind,
            "currency": ccy,
            "amount": str(signed_amt),
            "entry_date": body.entry_date.isoformat(),
        },
    )
    session.commit()
    session.refresh(entry)
    return {
        "status": "ok",
        "item": {
            "id": entry.id,
            "account": acct.name,
            "currency": entry.currency,
            "amount": money(entry.amount),
            "kind": entry.kind,
            "entry_date": entry.entry_date.isoformat(),
            "fx_to_usd": money(entry.fx_to_usd),
        },
    }
