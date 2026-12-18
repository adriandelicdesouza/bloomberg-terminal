"""RBAL: read-only Sharpe-improvement view (spec 04, "Portfolio optimizer").

Books nothing. Reads holdings (``pf.overview``), NAV, and stored daily closes
(``market.prices_daily``), then runs ``portfolio.optimizer``. Every value is a Val
(a number with its basis, or unavailable with the reason). ``build_rebalance`` is
pure and holds the arithmetic, so it can be tested without a database.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter
from portfolio.optimizer import (
    CASH,
    DEFAULT_COV_SHRINK,
    DEFAULT_FX_FEE,
    DEFAULT_MAX_WEIGHT,
    DEFAULT_TURNOVER_CAP,
    MIN_HISTORY_DAYS,
    PassBar,
    Proposal,
    StaleDataError,
    check_data_gate,
    cost_note,
    eligible_names,
    estimate_covariance,
    estimate_returns,
    full_rebuild,
    optimise_weights,
    validate,
)
from portfolio.run_log import input_hash
from sqlalchemy import text

from app.api.deps import SessionDep, unavailable
from app.api.routers.pf import overview
from app.api.routers.pf_statistics import _closes, _price_returns, resolve_rf
from app.api.routers.pf_views import _account

router = APIRouter(prefix="/api/pf", tags=["portfolio"])

_TWO_DP = Decimal("0.0001")
_CALENDAR_LOOKBACK = 800  # days, enough for two years of trading days


def _ok_money(v: Any) -> Decimal | None:
    """A money value from the overview: a plain decimal string, or a Val dict.

    ``pf.overview`` returns a plain string for a priced position and a Val
    (``{"status": ...}``) when the value is unavailable. Only the first is usable.
    """
    if isinstance(v, str):
        try:
            return Decimal(v)
        except ArithmeticError:
            return None
    if isinstance(v, dict) and v.get("status") == "ok":
        return Decimal(str(v["value"]))
    return None


def _w(x: Decimal) -> str:
    return str(x.quantize(_TWO_DP))


def _proposal_json(
    p: Proposal, nav_usd: Decimal, names: Mapping[str, str]
) -> dict[str, Any]:
    def usd(x: Decimal) -> str:
        return str((x * nav_usd).quantize(Decimal("0.01")))

    return {
        "status": p.status,
        "sharpe": str(p.sharpe),
        "current_sharpe": str(p.current_sharpe),
        "sharpe_change": str(p.sharpe_change),
        "turnover_one_way": _w(p.turnover),
        "notes": list(p.notes),
        "changes": [
            {
                "name": names.get(c.name, c.name),
                "current": _w(c.current),
                "proposed": _w(c.proposed),
                "delta": _w(c.delta),
                "current_usd": usd(c.current),
                "proposed_usd": usd(c.proposed),
                "delta_usd": usd(c.delta),
                "reportable": c.reportable,
            }
            for c in p.changes
        ],
    }


def _jsonable(d: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        if isinstance(v, date):
            out[k] = v.isoformat()
        elif isinstance(v, dict):
            out[k] = {n: str(w) for n, w in v.items()}
        else:
            out[k] = str(v)
    return out


def build_rebalance(
    *,
    holdings_usd: dict[str, Decimal],
    nav_usd: Decimal,
    usd_names: set[str],
    closes: dict[str, dict[date, Decimal]],
    rf_annual: Decimal,
    as_of: date,
    max_weight: Decimal = DEFAULT_MAX_WEIGHT,
    turnover_cap: Decimal = DEFAULT_TURNOVER_CAP,
    fx_fee_rate: Decimal = DEFAULT_FX_FEE,
    commission_per_trade: Decimal | None = None,
    holdout_days: int = PassBar().holdout_days,
    names: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run the optimiser on the book. Returns JSON-ready data; gaps are reported."""
    names = names or {}
    if nav_usd <= 0:
        return {
            "status": "unavailable",
            "reason": "NAV is zero, so weights are undefined",
        }

    latest = {n: max(c) for n, c in closes.items() if c}
    try:
        check_data_gate(latest, as_of)
    except StaleDataError as exc:
        return {"status": "unavailable", "reason": str(exc)}

    returns = {n: _price_returns(c) for n, c in closes.items() if n in holdings_usd}
    need = MIN_HISTORY_DAYS + holdout_days
    eligible, excluded = eligible_names(
        {n: list(r.values()) for n, r in returns.items()}, need
    )
    if not eligible:
        return {
            "status": "unavailable",
            "reason": f"no name has {need} trading days of returns",
            "excluded": excluded,
        }
    common = sorted(set.intersection(*(set(returns[n]) for n in eligible)))
    aligned = {n: [returns[n][d] for d in common] for n in eligible}

    current = {n: holdings_usd[n] / nav_usd for n in eligible}
    fit = {n: aligned[n][:-holdout_days] for n in eligible}
    hold = {n: aligned[n][-holdout_days:] for n in eligible}
    if len(common) < need:
        return {
            "status": "unavailable",
            "reason": f"only {len(common)} shared trading days; needs {need}",
            "excluded": excluded,
        }

    mu = estimate_returns(fit, as_of)
    cov = estimate_covariance(fit, shrink=DEFAULT_COV_SHRINK)
    capped = optimise_weights(
        mu, cov, rf_annual, current, max_weight=max_weight, turnover_cap=turnover_cap
    )
    rebuild = full_rebuild(mu, cov, rf_annual, max_weight=max_weight)
    weight_changes = {c.name: c.delta for c in capped.changes if c.name != CASH}
    costs = cost_note(
        weight_changes,
        nav_usd,
        usd_names & set(eligible),
        fx_fee_rate=fx_fee_rate,
        commission_per_trade=commission_per_trade,
    )
    passes = validate(
        capped.weights, current, hold, rf_annual, PassBar(holdout_days=holdout_days)
    )
    hash_inputs = {
        "as_of": as_of,
        "rf": rf_annual,
        "current": current,
        "max_weight": max_weight,
        "turnover_cap": turnover_cap,
        "fit_days": len(common) - holdout_days,
        "holdout_days": holdout_days,
    }
    return {
        "status": "ok",
        "as_of": as_of.isoformat(),
        "rf_annual": str(rf_annual),
        "input_hash": input_hash(hash_inputs),
        "hash_inputs": _jsonable(hash_inputs),
        "excluded": excluded,
        "expected_returns": {
            n: {"annual": str(mu.values[n]), "source": mu.sources[n]} for n in eligible
        },
        "capped": _proposal_json(capped, nav_usd, names),
        "full_rebuild": _proposal_json(rebuild, nav_usd, names),
        "cost_note": {
            "fx_fee_rate": str(costs.fx_fee_rate),
            "fx_fee_total": None
            if costs.fx_fee_total is None
            else str(costs.fx_fee_total),
            "commission_total": None
            if costs.commission_total is None
            else str(costs.commission_total),
            "trades": costs.trades,
            "note": "estimate only; not used in ranking",
        },
        "holdout": {
            "status": passes.status,
            "days": passes.holdout_days,
            "proposed_sharpe": None
            if passes.proposed_sharpe is None
            else str(passes.proposed_sharpe),
            "current_sharpe": None
            if passes.current_sharpe is None
            else str(passes.current_sharpe),
            "equal_weight_sharpe": None
            if passes.equal_weight_sharpe is None
            else str(passes.equal_weight_sharpe),
            "margin": str(passes.margin),
        },
    }


@router.get("/rebalance")
def rebalance(session: SessionDep, account: str = "MAIN") -> dict[str, Any]:
    """Read-only Sharpe-improvement proposal for the account's holdings (RBAL)."""
    acct = _account(session, account)
    ov = overview(session, account)
    if isinstance(ov, dict) and ov.get("status") == "unavailable":
        return unavailable(ov.get("reason", "holdings unavailable"))
    items = ov.get("positions", []) if isinstance(ov, dict) else []

    nav_row = session.execute(
        text(
            "SELECT nav_usd, as_of_date FROM pf.nav_daily WHERE account_id = :a "
            "ORDER BY as_of_date DESC LIMIT 1"
        ),
        {"a": acct.id},
    ).first()
    if nav_row is None:
        return {"status": "unavailable", "reason": "no NAV stored for this account"}
    nav_usd, as_of = Decimal(nav_row[0]), nav_row[1]

    holdings: dict[str, Decimal] = {}
    usd: set[str] = set()
    skipped: list[str] = []
    ids: dict[str, int] = {}
    for it in items:
        mv = _ok_money(it.get("market_value_usd"))
        key = str(it["instrument_id"])
        if mv is None or mv <= 0 or it.get("direction") != "long":
            skipped.append(key)
            continue
        holdings[key] = mv
        ids[key] = int(it["instrument_id"])
        if it.get("currency") == "USD":
            usd.add(key)

    rf_annual, rf_source = resolve_rf(session, "ust10")
    closes_by_id = _closes(
        session, list(ids.values()), as_of - timedelta(days=_CALENDAR_LOOKBACK)
    )
    closes = {k: closes_by_id.get(i, {}) for k, i in ids.items()}

    names = _display_names(session, list(ids.values()))
    result = build_rebalance(
        names=names,
        holdings_usd=holdings,
        nav_usd=nav_usd,
        usd_names=usd,
        closes=closes,
        rf_annual=rf_annual,
        as_of=as_of,
    )
    result["rf_source"] = rf_source
    result["skipped_positions"] = skipped
    _log_run(session, acct.id, as_of, result)
    return result


def _display_names(session, ids: list[int]) -> dict[str, str]:
    """Ticker or display symbol per instrument id, for the table labels."""
    if not ids:
        return {}
    rows = session.execute(
        text("SELECT id, display_symbol FROM ref.instruments WHERE id = ANY(:ids)"),
        {"ids": ids},
    ).all()
    return {str(r[0]): str(r[1]) for r in rows if r[1]}


def _log_run(session, account_id: int, as_of: date, result: dict[str, Any]) -> None:
    """Append the run to the append-only log (pf.rebalance_runs, migration 0027)."""
    if result.get("status") != "ok":
        return
    session.execute(
        text(
            "INSERT INTO pf.rebalance_runs "
            "(account_id, as_of_date, status, input_hash, inputs, result) "
            "VALUES (:a, :d, :s, :h, CAST(:i AS JSONB), CAST(:r AS JSONB))"
        ),
        {
            "a": account_id,
            "d": as_of,
            "s": result["status"],
            "h": result["input_hash"],
            "i": json.dumps(result.get("hash_inputs", {}), default=str),
            "r": json.dumps(result, default=str),
        },
    )
    session.commit()
