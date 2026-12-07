"""Portfolio strip, stats, NAV history and checks (PORT and the strip, #112).

Every value is computed here from stored rows with Decimal. A value that
cannot be computed is a ``unavailable`` Val with its reason, never zero.
Responses follow the shapes the PORT page declares (``PortExtras``,
``PortViews`` and ``shell/ChromeParts``).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter
from platform_data.result import Err
from pydantic import BaseModel
from sqlalchemy import select

from app.api.db.fx_daily import fx_to_usd
from app.api.db.models_market import YieldCurve
from app.api.db.models_pf import Account, NavDaily
from app.api.db.models_ref import Instrument
from app.api.db.pf_loader import LoaderError, load_events
from app.api.deps import SessionDep, iso, money, not_found
from app.api.routers import pf as pf_legacy
from app.api.val import Val, ok_val, unavailable_val

router = APIRouter(prefix="/api/pf", tags=["portfolio"])

PCT = Decimal("0.01")
UST10_TENOR_MONTHS = 120


def _account(session, name: str) -> Account:
    acct = session.scalar(select(Account).where(Account.name == name))
    if acct is None:
        raise not_found(f"account {name}")
    return acct


def _latest_nav(session, account_id: int) -> NavDaily | None:
    return session.scalar(
        select(NavDaily)
        .where(NavDaily.account_id == account_id)
        .order_by(NavDaily.as_of_date.desc())
        .limit(1)
    )


def _key_rates(session) -> list[dict[str, Any]]:
    rates: list[dict[str, Any]] = []
    fx = fx_to_usd(session, "EUR", _today())
    if isinstance(fx, Err):
        rates.append({"key": "EURUSD", "value": unavailable_val(fx.error.message)})
    else:
        rates.append(
            {
                "key": "EURUSD",
                "value": ok_val(
                    money(fx.value.rate),
                    fx.value.source,
                    fx.value.rate_date.isoformat(),
                ),
            }
        )
    curve = session.scalar(
        select(YieldCurve)
        .where(
            YieldCurve.curve_id == "UST_PAR",
            YieldCurve.tenor_months == UST10_TENOR_MONTHS,
        )
        .order_by(YieldCurve.curve_date.desc())
        .limit(1)
    )
    if curve is None:
        rates.append(
            {"key": "UST10", "value": unavailable_val("no UST 10y curve point stored")}
        )
    else:
        rates.append(
            {
                "key": "UST10",
                "value": ok_val(
                    money(curve.rate), curve.source, curve.curve_date.isoformat()
                ),
            }
        )
    return rates


def _usd_cash(nav: NavDaily) -> str | None:
    raw = (nav.cash_by_currency or {}).get("USD")
    return None if raw is None else money(Decimal(str(raw)))


def _today() -> dt.date:
    return dt.datetime.now(dt.UTC).date()


def _overview(session, acct: Account) -> dict:
    return pf_legacy.overview(session=session, account=acct.name)


class PortfolioSummary(BaseModel):
    nav: str
    dayPnl: str
    dayPct: str | None
    totalPnl: str
    cash: str | None
    positions: str
    asOf: str
    rates: list[dict[str, Any]]


@router.get("/summary", response_model=Val[PortfolioSummary])
def summary(session: SessionDep, account: str = "MAIN") -> dict:
    """The portfolio strip: NAV and P&L from the latest stored NAV row."""
    acct = _account(session, account)
    nav = _latest_nav(session, acct.id)
    if nav is None:
        return unavailable_val("no NAV rows stored for this account")
    ov = _overview(session, acct)
    if ov.get("status") != "ok":
        return unavailable_val(ov.get("reason", "ledger unavailable"))
    day_pct = None
    base = nav.nav_usd - nav.day_pnl_usd
    if base != 0:
        day_pct = money((nav.day_pnl_usd / base * 100).quantize(PCT))
    value = PortfolioSummary(
        nav=money(nav.nav_usd),
        dayPnl=money(nav.day_pnl_usd),
        dayPct=day_pct,
        totalPnl=money(nav.total_pnl_usd),
        cash=_usd_cash(nav),
        positions=str(len(ov["positions"])),
        asOf=nav.as_of_date.isoformat(),
        rates=_key_rates(session),
    )
    return ok_val(value.model_dump(), "nav_daily", nav.as_of_date.isoformat())


class StatsRow(BaseModel):
    id: str
    display_name: str
    weight: Val[str]
    risk_share: Val[str]


class StatsResponse(BaseModel):
    status: Literal["ok", "unavailable"] = "ok"
    reason: str | None = None
    rows: list[StatsRow]
    as_of: str


@router.get("/stats", response_model=StatsResponse)
def stats(session: SessionDep, account: str = "MAIN") -> dict:
    """Weights of each position by absolute market value. Risk share needs a
    covariance model that is not stored yet, so it is unavailable."""
    acct = _account(session, account)
    ov = _overview(session, acct)
    if ov.get("status") != "ok":
        return {
            "status": "unavailable",
            "reason": ov.get("reason"),
            "rows": [],
            "as_of": "",
        }
    positions = ov["positions"]
    ids = [int(p["instrument_id"]) for p in positions]
    names = (
        dict(
            session.execute(
                select(Instrument.id, Instrument.display_symbol).where(
                    Instrument.id.in_(ids)
                )
            ).all()
        )
        if ids
        else {}
    )
    mvs = [
        Decimal(p["market_value_usd"])
        if isinstance(p.get("market_value_usd"), str)
        else None
        for p in positions
    ]
    gross = sum((abs(m) for m in mvs if m is not None), Decimal(0))
    risk_reason = "no covariance model stored for risk share (not built yet)"
    rows = []
    for p, mv in zip(positions, mvs, strict=True):
        iid = int(p["instrument_id"])
        if mv is None:
            weight: dict[str, Any] = unavailable_val(
                "no mark stored for this instrument"
            )
        elif gross == 0:
            weight = unavailable_val("no non-zero market value to weight")
        else:
            weight = ok_val(
                money((abs(mv) / gross * 100).quantize(PCT)), "pf overview", None
            )
        rows.append(
            {
                "id": str(iid),
                "display_name": names.get(iid, str(iid)),
                "weight": weight,
                "risk_share": unavailable_val(risk_reason),
            }
        )
    as_of = _latest_nav(session, acct.id)
    return {
        "status": "ok",
        "rows": rows,
        "as_of": as_of.as_of_date.isoformat() if as_of else "",
    }


class HistoryRow(BaseModel):
    date: str
    nav_usd: Val[str]
    day_pnl_usd: Val[str]


class HistoryResponse(BaseModel):
    status: Literal["ok", "unavailable"] = "ok"
    reason: str | None = None
    rows: list[HistoryRow]
    as_of: str


@router.get("/history", response_model=HistoryResponse)
def history(session: SessionDep, account: str = "MAIN", limit: int = 365) -> dict:
    """NAV history, oldest first. No stored rows is unavailable, never zero."""
    acct = _account(session, account)
    rows = session.scalars(
        select(NavDaily)
        .where(NavDaily.account_id == acct.id)
        .order_by(NavDaily.as_of_date.desc())
        .limit(min(max(limit, 1), 3650))
    ).all()
    if not rows:
        return {
            "status": "unavailable",
            "reason": "no NAV rows stored for this account",
            "rows": [],
            "as_of": "",
        }
    rows = sorted(rows, key=lambda r: r.as_of_date)
    as_of = rows[-1].as_of_date.isoformat()
    return {
        "status": "ok",
        "rows": [
            {
                "date": r.as_of_date.isoformat(),
                "nav_usd": ok_val(money(r.nav_usd), "nav_daily", iso(r.as_of_date)),
                "day_pnl_usd": ok_val(
                    money(r.day_pnl_usd), "nav_daily", iso(r.as_of_date)
                ),
            }
            for r in rows
        ],
        "as_of": as_of,
    }


class CheckRow(BaseModel):
    id: str
    check: str
    status: Literal["pass", "warn", "fail"]
    message: str


class ChecksResponse(BaseModel):
    status: Literal["ok", "unavailable"] = "ok"
    reason: str | None = None
    rows: list[CheckRow]
    as_of: str


@router.get("/checks", response_model=ChecksResponse)
def checks(session: SessionDep, account: str = "MAIN") -> dict:
    """Derived checks on the ledger, marks and NAV. Each row states its result."""
    acct = _account(session, account)
    as_of = dt.datetime.now(dt.UTC).date().isoformat()
    try:
        events = load_events(session, acct.id)
    except LoaderError as exc:
        return {
            "status": "ok",
            "rows": [
                CheckRow(
                    id="ledger", check="Ledger replays", status="fail", message=str(exc)
                ).model_dump()
            ],
            "as_of": as_of,
        }
    rows = [
        CheckRow(
            id="ledger",
            check="Ledger replays",
            status="pass",
            message=f"{len(events)} events replayed",
        )
    ]
    ov = _overview(session, acct)
    positions = ov.get("positions", [])
    no_mark = [p for p in positions if not isinstance(p.get("market_value_usd"), str)]
    if no_mark:
        rows.append(
            CheckRow(
                id="marks",
                check="Marks stored",
                status="warn",
                message=f"{len(no_mark)} positions have no usable mark",
            )
        )
    else:
        rows.append(
            CheckRow(
                id="marks",
                check="Marks stored",
                status="pass",
                message=f"all {len(positions)} positions valued",
            )
        )
    nav = _latest_nav(session, acct.id)
    if nav is None:
        rows.append(
            CheckRow(
                id="nav",
                check="NAV stored",
                status="warn",
                message="no NAV rows stored yet",
            )
        )
    else:
        rows.append(
            CheckRow(
                id="nav",
                check="NAV stored",
                status="pass",
                message=f"latest NAV {nav.as_of_date.isoformat()}",
            )
        )
    return {"status": "ok", "rows": [r.model_dump() for r in rows], "as_of": as_of}
