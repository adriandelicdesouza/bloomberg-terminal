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
from portfolio import checks as checks_lib
from portfolio import statistics as stats_lib
from pydantic import BaseModel
from sqlalchemy import select, text

from app.api.db.fx_daily import fx_to_usd
from app.api.db.models_market import YieldCurve
from app.api.db.models_pf import Account, NavDaily
from app.api.db.pf_loader import LoaderError, load_events
from app.api.deps import SessionDep, iso, money, not_found
from app.api.routers import pf as pf_legacy
from app.api.routers.pf_holdings import coverage_of
from app.api.val import Val, ok_val, unavailable_val

router = APIRouter(prefix="/api/pf", tags=["portfolio"])

PCT = Decimal("0.01")
LIMITS = checks_lib.Limits()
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


def _usd_cash(session, nav: NavDaily) -> Decimal | None:
    """Cash of every currency in USD at the NAV date, as the NAV counts it.

    None when a currency has no stored rate: the total is then unknown, not USD-only.
    """
    total = Decimal(0)
    for ccy, raw in (nav.cash_by_currency or {}).items():
        amount = Decimal(str(raw))
        if ccy == "USD":
            total += amount
            continue
        rate = fx_to_usd(session, ccy, nav.as_of_date)
        if isinstance(rate, Err):
            return None
        total += amount * rate.value.rate
    return total


def _holdings_usd(positions: list[dict[str, Any]]) -> Decimal | None:
    """Sum of the positions' USD market values; None if any position has none."""
    total = Decimal(0)
    for p in positions:
        mv = p.get("market_value_usd")
        if not isinstance(mv, str):
            return None
        total += Decimal(mv)
    return total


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
    # NAV = holdings + cash + other. ``other`` is whatever the first two do not
    # explain (accruals, margin, or marks dated differently from the NAV date).
    holdings: str | None = None
    other: str | None = None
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
    cash = _usd_cash(session, nav)
    holdings = _holdings_usd(ov["positions"])
    other = None if cash is None or holdings is None else nav.nav_usd - cash - holdings
    value = PortfolioSummary(
        nav=money(nav.nav_usd),
        dayPnl=money(nav.day_pnl_usd),
        dayPct=day_pct,
        totalPnl=money(nav.total_pnl_usd),
        cash=money(cash),
        holdings=money(holdings),
        other=money(other),
        positions=str(len(ov["positions"])),
        asOf=nav.as_of_date.isoformat(),
        rates=_key_rates(session),
    )
    return ok_val(value.model_dump(), "nav_daily", nav.as_of_date.isoformat())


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
def history(
    session: SessionDep,
    account: str = "MAIN",
    limit: int = 365,
    start: dt.date | None = None,
    end: dt.date | None = None,
) -> dict:
    """NAV history, oldest first, optionally within ``start`` to ``end`` (inclusive).

    No stored rows is unavailable, never zero.
    """
    acct = _account(session, account)
    q = select(NavDaily).where(NavDaily.account_id == acct.id)
    if start is not None:
        q = q.where(NavDaily.as_of_date >= start)
    if end is not None:
        q = q.where(NavDaily.as_of_date <= end)
    rows = session.scalars(
        q.order_by(NavDaily.as_of_date.desc()).limit(min(max(limit, 1), 3650))
    ).all()
    if not rows:
        return {
            "status": "unavailable",
            "reason": "no NAV rows stored for this account in this range",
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
    status: Literal["pass", "warn", "fail", "na"]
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
    rows.extend(_pm_checks(session, acct, positions))
    return {"status": "ok", "rows": [r.model_dump() for r in rows], "as_of": as_of}


def _pm_checks(session, acct: Account, positions: list[dict]) -> list[CheckRow]:
    """PM risk and compliance checks. Missing inputs give na, never a pass."""
    from app.api.routers.pf_holdings import (
        CASH_BUCKET,
        _active_levels,
        _bucket_targets,
        _cash_usd,
        _classifications,
        _names,
        subgroup_of,
    )
    from app.api.routers.pf_statistics import _flows

    ids = [int(p["instrument_id"]) for p in positions]
    names = _names(session, ids)
    classes = _classifications(session, ids)
    cash = _cash_usd(session, acct.name) or Decimal(0)
    values: dict[int, Decimal] = {}
    for p in positions:
        mv = p.get("market_value_usd")
        if isinstance(mv, str):
            values[int(p["instrument_id"])] = Decimal(mv)
    total = sum(values.values(), Decimal(0)) + cash
    out: list[checks_lib.CheckResult] = []
    if total > 0 and len(values) == len(positions):

        def w(x: Decimal) -> Decimal:
            return x / total * 100

        by_name: dict[str, Decimal] = {}
        by_sector: dict[str, Decimal] = {}
        by_class: dict[str, Decimal] = {}
        for iid, v in values.items():
            inst = names.get(iid)
            kind = inst.kind if inst else ""
            sym = inst.display_symbol if inst else str(iid)
            by_name[sym] = w(v)
            if kind == "equity":
                sec = subgroup_of(kind, classes.get(iid, {}).get("sector"))
                by_sector[sec] = by_sector.get(sec, Decimal(0)) + w(v)
            cls = coverage_of(kind)
            by_class[cls] = by_class.get(cls, Decimal(0)) + w(v)
        if cash:
            by_class[CASH_BUCKET] = w(cash)
        out.append(checks_lib.single_name(by_name, LIMITS))
        out.append(checks_lib.sector_limit(by_sector, LIMITS))
        out.append(
            checks_lib.target_drift(
                by_class, _bucket_targets(session, acct.name, "group"), LIMITS
            )
        )
    else:
        na = "some positions have no value, so weights are not computed"
        out += [
            checks_lib.CheckResult(
                "single_name", "Single-name concentration", "na", na
            ),
            checks_lib.CheckResult("sector", "Sector limit", "na", na),
            checks_lib.CheckResult("drift", "Target allocation drift", "na", na),
        ]
    nav = session.execute(
        select(NavDaily.as_of_date, NavDaily.nav_usd)
        .where(NavDaily.account_id == acct.id)
        .order_by(NavDaily.as_of_date)
    ).all()
    summary = None
    if len(nav) >= 2:
        series = [(d, Decimal(v)) for d, v in nav]
        rets = stats_lib.daily_returns(series, _flows(session, acct.id, nav[0][0]))
        summary = stats_lib.summarise(nav[0][0], rets, Decimal(0))
    dd = None if summary is None else summary.current_drawdown * 100
    var = None if summary is None else summary.var_95
    out.append(checks_lib.drawdown(dd, LIMITS))
    out.append(checks_lib.var_check(None if var is None else var * 100, LIMITS))
    levels = _active_levels(session, acct.name, ids)
    rows_in = []
    for p in positions:
        iid = int(p["instrument_id"])
        if iid not in levels:
            continue
        mark = p.get("mark")
        last = (
            Decimal(mark["value"])
            if isinstance(mark, dict) and mark.get("status") == "ok"
            else None
        )
        inst = names.get(iid)
        tp, sl, direction = levels[iid]
        rows_in.append(
            (inst.display_symbol if inst else str(iid), last, tp, sl, direction)
        )
    out.extend(checks_lib.tp_sl_triggers(rows_in))
    if not rows_in:
        out.append(
            checks_lib.CheckResult(
                "tpsl", "TP/SL triggers", "na", "no active paper TP/SL levels"
            )
        )
    return [CheckRow(**vars(r)) for r in out]


@router.get("/activity")
def activity(
    session: SessionDep,
    account: str = "MAIN",
    start: dt.date | None = None,
    end: dt.date | None = None,
    limit: int = 500,
) -> dict:
    """Trades and cash movements in one list, newest first, within ``start`` to ``end``.

    Cash rows that a trade created (the trade's own settlement) are left out; the
    trade row already shows them. Amounts are the stored native values.
    """
    acct = _account(session, account)
    cap = min(max(limit, 1), 2000)
    where = "t.account_id = :a"
    params: dict[str, Any] = {"a": acct.id, "n": cap}
    if start is not None:
        where += " AND {d} >= :s"
        params["s"] = start
    if end is not None:
        where += " AND {d} <= :e"
        params["e"] = end
    trades = session.execute(
        text(
            "SELECT t.trade_date, 'trade', t.side, i.display_symbol, t.quantity, "
            "t.price, t.currency, (t.quantity * t.price), t.id "
            "FROM pf.trades t JOIN ref.instruments i ON i.id = t.instrument_id WHERE "
            + where.format(d="t.trade_date")
            + " ORDER BY t.trade_date DESC, t.id DESC LIMIT :n"
        ),
        params,
    ).all()
    cash = session.execute(
        text(
            "SELECT t.entry_date, 'cash', t.kind, NULL, NULL, NULL, t.currency, "
            "t.amount, t.id FROM pf.cash_ledger t WHERE "
            + where.format(d="t.entry_date")
            + " AND t.trade_id IS NULL AND t.corporate_action_id IS NULL"
            " ORDER BY t.entry_date DESC, t.id DESC LIMIT :n"
        ),
        params,
    ).all()
    merged = sorted(
        [*trades, *cash], key=lambda r: (r[0], r[8], r[1] == "trade"), reverse=True
    )[:cap]
    return {
        "status": "ok",
        "rows": [
            {
                "id": f"{r[1]}-{r[8]}",
                "date": r[0].isoformat(),
                "type": r[1],
                "kind": r[2],
                "symbol": r[3],
                "quantity": None if r[4] is None else money(Decimal(r[4])),
                "price": None if r[5] is None else money(Decimal(r[5])),
                "currency": r[6],
                "amount": money(Decimal(r[7])),
            }
            for r in merged
        ],
        "as_of": dt.datetime.now(dt.UTC).date().isoformat(),
    }
