"""Portfolio statistics for PORT tab 2: returns, risk, drawdown, benchmark, correlation.

Reads the account's NAV history and external cash flows (``pf.nav_daily``,
``pf.cash_ledger``) and the stored daily closes of the held instruments and of the
benchmark (``market.prices_daily``). The arithmetic is in ``portfolio.statistics``.
Every value is a Val: a number with its basis, or unavailable with the reason.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, HTTPException
from portfolio.statistics import (
    MIN_OBS,
    DayReturn,
    attribute_pnl,
    daily_returns,
    drawdown_series,
    pair_stats,
    relative_stats,
    summarise,
    trading_days,
    wealth_index,
)
from sqlalchemy import select, text

from app.api.db.models_market import YieldCurve
from app.api.db.models_ref import Instrument
from app.api.deps import SessionDep, unavailable
from app.api.routers.pf import overview
from app.api.routers.pf_holdings import _classifications, subgroup_of
from app.api.routers.pf_views import UST10_TENOR_MONTHS, _account

router = APIRouter(prefix="/api/pf", tags=["portfolio"])

BENCHMARK = "SPY"
_TWO_DP = Decimal("0.01")
_SOURCE = "pf nav"
_PRICES = "prices_daily"
_NO_RETURNS = "no returns"
_NEEDS_RETURNS = f"needs at least {MIN_OBS} daily returns"
_NEEDS_OVERLAP = f"needs at least {MIN_OBS} shared days"
_NO_DOWNSIDE = "no returns below the risk-free rate, so the downside deviation is zero"


def _pct(x: Decimal | None) -> Decimal | None:
    return None if x is None else x * 100


def _val(
    value: Decimal | None, reason: str, source: str, as_of: str | None
) -> dict[str, Any]:
    if value is None:
        return unavailable(reason)
    return {
        "status": "ok",
        "value": str(value.quantize(_TWO_DP, rounding=ROUND_HALF_UP)),
        "source": source,
        "as_of": as_of,
    }


def _metric(
    key: str,
    label: str,
    unit: str,
    value: Decimal | None,
    reason: str,
    as_of: str,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "unit": unit,
        "value": _val(value, reason, _SOURCE, as_of),
    }


def _flows(session: SessionDep, account_id: int, start: date) -> dict[date, Decimal]:
    """External flows in USD by entry date; a non-USD flow with no rate is skipped."""
    rows = session.execute(
        text(
            "SELECT entry_date, amount, currency, fx_to_usd FROM pf.cash_ledger "
            "WHERE account_id = :a AND kind IN ('deposit', 'withdrawal') "
            "AND entry_date >= :s"
        ),
        {"a": account_id, "s": start},
    ).all()
    flows: dict[date, Decimal] = {}
    for entry_date, amount, currency, fx in rows:
        if currency == "USD":
            usd = Decimal(amount)
        elif fx:
            usd = Decimal(amount) * Decimal(fx)
        else:
            continue
        flows[entry_date] = flows.get(entry_date, Decimal(0)) + usd
    return flows


def _closes(
    session: SessionDep, ids: list[int], start: date
) -> dict[int, dict[date, Decimal]]:
    if not ids:
        return {}
    rows = session.execute(
        text(
            "SELECT instrument_id, trade_date, close FROM market.prices_daily "
            "WHERE instrument_id = ANY(:ids) AND trade_date >= :s "
            "ORDER BY trade_date"
        ),
        {"ids": ids, "s": start},
    ).all()
    out: dict[int, dict[date, Decimal]] = {}
    for iid, d, close in rows:
        out.setdefault(int(iid), {})[d] = Decimal(close)
    return out


def _price_returns(closes: dict[date, Decimal]) -> dict[date, Decimal]:
    days = sorted(closes)
    out: dict[date, Decimal] = {}
    for prev, cur in zip(days, days[1:], strict=False):
        if closes[prev] > 0:
            out[cur] = closes[cur] / closes[prev] - 1
    return out


def _unavailable_block(base: dict[str, Any], reason: str) -> dict[str, Any]:
    return {
        **base,
        "status": "unavailable",
        "reason": reason,
        "window": None,
        "metrics": [],
        "drawdown": None,
        "benchmark": None,
        "correlation": None,
    }


LOOKBACKS = ("all", "1m", "3m", "6m", "ytd", "1y")
_LOOKBACK_DAYS = {"1m": 30, "3m": 91, "6m": 182, "1y": 365}


def lookback_start(lookback: str, today: date) -> date | None:
    """First calendar day of the window; None means the whole history."""
    if lookback == "ytd":
        return date(today.year, 1, 1)
    days = _LOOKBACK_DAYS.get(lookback)
    return None if days is None else today - timedelta(days=days)


def resolve_rf(session: SessionDep, rf: str) -> tuple[Decimal, str]:
    """Annual risk-free rate as a decimal and where it came from.

    ``ust10`` (the default) reads the latest stored UST 10y par yield (percent);
    ``dgs10`` is the same series under its FRED name. Anything else is a decimal
    the caller chose (0.04 = 4%). With no stored yield the rate is 0 and says so.
    """
    key = rf.strip().lower()
    if key in ("ust10", "dgs10"):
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
            return Decimal(0), "none: no UST 10y yield stored, so 0 is used"
        return (
            Decimal(curve.rate) / 100,
            f"UST 10y par yield {curve.curve_date.isoformat()} ({curve.source})",
        )
    try:
        return Decimal(rf), "set by the user"
    except InvalidOperation as exc:
        raise HTTPException(
            status_code=422, detail="rf must be ust10 or a decimal, e.g. 0.04"
        ) from exc


def _pnl_attribution(session: SessionDep, positions: list[dict[str, Any]]) -> dict:
    """Unrealised P&L (USD) by sector and by security, from the ledger overview."""
    ids = [int(p["instrument_id"]) for p in positions]
    names = {
        r.id: r
        for r in (
            session.scalars(select(Instrument).where(Instrument.id.in_(ids))).all()
            if ids
            else []
        )
    }
    classes = _classifications(session, ids)
    by_sec: list[tuple[str, Decimal]] = []
    by_sector: list[tuple[str, Decimal]] = []
    skipped: list[str] = []
    for p in positions:
        iid = int(p["instrument_id"])
        inst = names.get(iid)
        sym = inst.display_symbol if inst else str(iid)
        pnl = p.get("unrealized_usd")
        if not isinstance(pnl, str):
            skipped.append(sym)
            continue
        kind = inst.kind if inst else ""
        by_sec.append((sym, Decimal(pnl)))
        by_sector.append(
            (subgroup_of(kind, classes.get(iid, {}).get("sector")), Decimal(pnl))
        )

    def rows(items: list[tuple[str, Decimal]]) -> list[dict[str, Any]]:
        return [
            {
                "name": g,
                "pnl_usd": _val(v, "", "ledger", None),
                "share_pct": _val(
                    None if s is None else s * 100, "no P&L", "ledger", None
                ),
            }
            for g, v, s in attribute_pnl(items)
        ]

    return {
        "basis": "Unrealised P&L on open positions, USD, from stored marks",
        "by_sector": rows(by_sector),
        "by_security": rows(by_sec),
        "skipped": skipped,
    }


def _series(points: list[tuple[date, Decimal]], scale: Decimal = Decimal(1)) -> list:
    return [
        {"date": d.isoformat(), "value": str((v * scale).quantize(_TWO_DP))}
        for d, v in points
    ]


@router.get("/statistics")
def statistics(
    session: SessionDep,
    account: str = "MAIN",
    rf: str = "ust10",
    lookback: str = "all",
    benchmark: str = BENCHMARK,
) -> dict[str, Any]:
    """Portfolio statistics from the NAV history, with external flows removed.

    ``rf`` is ``ust10`` (default, the stored UST 10y yield) or an annual decimal
    (0.04 = 4%). ``lookback`` limits the window; ``benchmark`` is a stored symbol.
    """
    if lookback not in LOOKBACKS:
        raise HTTPException(
            status_code=422, detail=f"lookback must be one of {', '.join(LOOKBACKS)}"
        )
    rf_annual, rf_source = resolve_rf(session, rf)

    acct = _account(session, account)
    base: dict[str, Any] = {
        "status": "ok",
        "reason": None,
        "rf_annual": str(rf_annual),
        "rf_source": rf_source,
        "lookback": lookback,
        "as_of": None,
    }
    nav = session.execute(
        text(
            "SELECT as_of_date, nav_usd FROM pf.nav_daily "
            "WHERE account_id = :a ORDER BY as_of_date"
        ),
        {"a": acct.id},
    ).all()
    if len(nav) < 2:
        return _unavailable_block(
            base, "need at least two NAV days before statistics can be computed"
        )

    # Only funded weekdays count: pre-funding zero-NAV days and weekends are dropped.
    navs, flows = trading_days(
        [(d, Decimal(v)) for d, v in nav], _flows(session, acct.id, nav[0][0])
    )
    if len(navs) < 2:
        return _unavailable_block(
            base,
            "need at least two funded trading days before statistics can be computed",
        )

    cutoff = lookback_start(lookback, navs[-1][0])
    if cutoff is not None:
        # Keep the last NAV on or before the cutoff as the base day of the window.
        first = max((i for i, r in enumerate(navs) if r[0] <= cutoff), default=0)
        navs = navs[first:]
        if len(navs) < 2:
            return _unavailable_block(
                base, f"fewer than two NAV days in the {lookback} window"
            )

    start = navs[0][0]
    as_of = navs[-1][0].isoformat()
    returns: list[DayReturn] = daily_returns(navs, flows)
    index = wealth_index(start, returns)
    summary = summarise(start, returns, rf_annual)
    if summary is None:
        return _unavailable_block(base, f"{_NEEDS_RETURNS} (have 0)")

    s = summary
    ratio_reason = f"{_NEEDS_RETURNS} (have {s.n})"
    sortino_reason = _NO_DOWNSIDE if s.cagr is not None else ratio_reason
    metrics = [
        _metric(
            "total_return",
            "Total return",
            "%",
            _pct(s.total_return),
            _NO_RETURNS,
            as_of,
        ),
        _metric(
            "cagr", "Annualised return (CAGR)", "%", _pct(s.cagr), ratio_reason, as_of
        ),
        _metric(
            "volatility",
            "Volatility (annualised)",
            "%",
            _pct(s.volatility),
            ratio_reason,
            as_of,
        ),
        _metric("sharpe", "Sharpe ratio", "x", s.sharpe, ratio_reason, as_of),
        _metric("sortino", "Sortino ratio", "x", s.sortino, sortino_reason, as_of),
        _metric(
            "calmar",
            "Calmar ratio",
            "x",
            s.calmar,
            "needs a drawdown and enough returns",
            as_of,
        ),
        _metric(
            "var_95",
            "1-day VaR 95% (historical)",
            "%",
            _pct(s.var_95),
            ratio_reason,
            as_of,
        ),
        _metric("best_day", "Best day", "%", _pct(s.best_day), _NO_RETURNS, as_of),
        _metric("worst_day", "Worst day", "%", _pct(s.worst_day), _NO_RETURNS, as_of),
        _metric(
            "pct_positive",
            "Positive days",
            "%",
            _pct(s.pct_positive),
            _NO_RETURNS,
            as_of,
        ),
    ]
    drawdown = {
        "max": _val(_pct(s.max_drawdown), _NO_RETURNS, _SOURCE, as_of),
        "peak": s.peak_day.isoformat(),
        "trough": s.trough_day.isoformat(),
        "current": _val(_pct(s.current_drawdown), _NO_RETURNS, _SOURCE, as_of),
    }

    # Beta and correlation of the portfolio's daily returns on the benchmark's.
    bench_symbol = benchmark.strip().upper() or BENCHMARK
    bench_row = session.scalars(
        select(Instrument).where(Instrument.display_symbol == bench_symbol)
    ).first()
    bench_block: dict[str, Any] | None = None
    equity: list[dict[str, Any]] = []
    if bench_row is not None:
        bench_closes = _closes(session, [bench_row.id], start).get(bench_row.id, {})
        bench_rets = _price_returns(bench_closes)
        port_by_day = {r.day: r.ret for r in returns}
        corr, beta, overlap = pair_stats(port_by_day, bench_rets)
        overlap_reason = f"{_NEEDS_OVERLAP} (have {overlap})"
        rel = relative_stats(port_by_day, bench_rets, rf_annual)
        bench_block = {
            "symbol": bench_symbol,
            "overlap_days": overlap,
            "correlation": _val(corr, overlap_reason, _PRICES, as_of),
            "beta": _val(beta, overlap_reason, _PRICES, as_of),
            "alpha": _val(_pct(rel.alpha), overlap_reason, _PRICES, as_of),
            "tracking_error": _val(
                _pct(rel.tracking_error),
                f"{overlap_reason}, or no active-return variation",
                _PRICES,
                as_of,
            ),
            "information_ratio": _val(
                rel.information_ratio,
                f"{overlap_reason}, or no active-return variation",
                _PRICES,
                as_of,
            ),
        }
        # Benchmark growth on the portfolio's days only, so both lines share dates.
        growth = Decimal(1)
        bench_index = [(start, growth)]
        for r in returns:
            growth *= Decimal(1) + bench_rets.get(r.day, Decimal(0))
            bench_index.append((r.day, growth))
        bench_by_day = dict(bench_index)
        equity = [
            {
                "date": d.isoformat(),
                "portfolio": str((w * 100).quantize(_TWO_DP)),
                "benchmark": str((bench_by_day[d] * 100).quantize(_TWO_DP)),
            }
            for d, w in index
        ]
    if not equity:
        equity = [
            {
                "date": d.isoformat(),
                "portfolio": str((w * 100).quantize(_TWO_DP)),
                "benchmark": None,
            }
            for d, w in index
        ]

    # Correlation matrix of the held instruments' own daily returns.
    ov = overview(session, acct.name)
    positions = ov.get("positions", []) if ov.get("status") != "unavailable" else []
    ids = [int(p["instrument_id"]) for p in positions]
    names: dict[int, str] = {}
    if ids:
        for row in session.scalars(
            select(Instrument).where(Instrument.id.in_(ids))
        ).all():
            names[row.id] = row.display_symbol
    closes = _closes(session, ids, start)
    series = {iid: _price_returns(closes[iid]) for iid in ids if iid in closes}
    symbols = sorted(series, key=lambda i: names.get(i, str(i)))
    matrix: list[list[dict[str, Any]]] = []
    for a in symbols:
        cells = []
        for b in symbols:
            if a == b:
                cells.append(_val(Decimal(1), "", _PRICES, as_of))
                continue
            corr, _, overlap = pair_stats(series[a], series[b])
            cells.append(
                _val(corr, f"{_NEEDS_OVERLAP} (have {overlap})", _PRICES, as_of)
            )
        matrix.append(cells)
    correlation = {
        "symbols": [{"id": str(i), "name": names.get(i, str(i))} for i in symbols],
        "matrix": matrix,
        "reason": None if symbols else "no held instrument has stored daily closes yet",
    }

    return {
        **base,
        "as_of": as_of,
        "window": {"start": start.isoformat(), "end": as_of, "observations": s.n},
        "metrics": metrics,
        "drawdown": drawdown,
        "benchmark": bench_block,
        "equity": equity,
        "drawdown_series": _series(drawdown_series(index), Decimal(100)),
        "attribution": _pnl_attribution(session, positions),
        "correlation": correlation,
        "note": (
            "Time-weighted returns with deposits and withdrawals removed. "
            "252 trading days a year. Ratios need 20 or more daily returns."
        ),
    }
