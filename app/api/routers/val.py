"""Valuation routes for the VAL and DCF pages (#207, M3).

Every DCF number comes from ``erp_engine`` (see ``app/api/valuation``). The assumptions
behind a run are derived from stored SEC facts, the FRED 10-year rate, Damodaran's
implied ERP and Yahoo's beta, and every one is listed with its rule in the run's inputs.
When an input is missing the route answers unavailable with the reason.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation

from erp_engine.core.errors import EngineError
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api import sec_restatements
from app.api.cik import resolve_cik
from app.api.db.models_ref import Instrument
from app.api.db.models_val import ValuationRun
from app.api.deps import SessionDep, iso, not_found
from app.api.val import Val, ok_val, unavailable_val
from app.api.valuation import confluence, runner
from app.api.valuation import sensitivity as sensitivity_grid
from app.api.valuation.assumptions import FORECAST_YEARS, Unavailable, capm_wacc
from app.api.valuation.audit import AUDIT_VS_PRIOR, TERMINAL_SHARE_WARN
from app.api.valuation.history import annual_history
from app.api.valuation.input_series import (
    DEFAULT_WINDOW,
    MIN_SELF_HISTORY,
    WINDOWS,
    cagr,
    histogram,
    percentile_rank,
)
from app.api.valuation.market import closes
from app.api.valuation.service import Bundle, get_bundle
from app.api.valuation.stats import band
from app.worker import ondemand

router = APIRouter(prefix="/api/val", tags=["valuation"])

D = Decimal
SOURCE = "erp_engine"
MILLION = D(1_000_000)


def _instrument(session, instrument_id: int) -> Instrument:
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    return inst


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _q(x: D, places: str = "0.000001") -> str:
    return str(x.quantize(D(places)))


def _pct(x: D) -> str:
    """A fraction as percent units, which the browser formats as ``12.3%``."""
    return _q(x * 100, "0.0001")


def _terminal_share(res) -> D | None:
    """PV of terminal value over total PV. None when the total is zero (undefined)."""
    total = res.sum_pv_flows + res.pv_terminal
    return None if total == 0 else res.pv_terminal / total


def _bundle(session, instrument_id: int) -> Bundle | Val:
    inst = _instrument(session, instrument_id)
    # A searched company has no SEC history until its facts load; load them now.
    facts = ondemand.ensure("facts", instrument_id)
    if not facts.ok:
        return unavailable_val(facts.reason or "no SEC facts stored for this company")
    try:
        return get_bundle(session, inst, _now())
    except Unavailable as exc:
        return unavailable_val(str(exc))


def _prior_assumption(prior: ValuationRun | None, key: str) -> D | None:
    if prior is None:
        return None
    raw = (prior.inputs or {}).get("assumptions", {}).get(key)
    return D(raw) if raw not in (None, "") else None


def _val(value: str | None, as_of: str, reason: str = "no prior run") -> Val:
    if value is None:
        return unavailable_val(reason)
    return ok_val(value, SOURCE, as_of)


def _row(
    key: str,
    label: str,
    fmt: str,
    cur: str,
    prior: str | None,
    change: str | None,
    as_of: str,
    source: str = SOURCE,
) -> dict:
    return {
        "key": key,
        "label": label,
        "format": fmt,
        "prior": _val(prior, as_of),
        "current": ok_val(cur, source, as_of),
        "change": _val(change, as_of),
        "source": source,
        "as_of": as_of,
    }


def _pct_change(cur: D, prior: D | None) -> str | None:
    if prior is None or prior == 0:
        return None
    return _pct(cur / prior - 1)


def _pts_change(cur: D, prior: D | None) -> str | None:
    return None if prior is None else _pct(cur - prior)


@router.get("/{instrument_id}/latest", response_model=Val[dict])
def latest(instrument_id: int, session: SessionDep) -> dict:
    b = _bundle(session, instrument_id)
    if not isinstance(b, Bundle):
        return b
    a, res, prior = b.assumptions, b.result, b.prior
    as_of = iso(b.run.run_ts)
    fair = res.per_share.value
    price = a.price or D(0)
    upside = fair / price - 1 if price else None
    p_fair = prior.per_share if prior else None
    p_price = _prior_assumption(prior, "price")
    p_wacc = _prior_assumption(prior, "wacc")
    p_tg = _prior_assumption(prior, "terminal_growth")
    p_upside = p_fair / p_price - 1 if p_fair is not None and p_price else None
    share = _terminal_share(res)
    rows = [
        _row(
            "fair_value",
            "Fair value / share",
            "price",
            _q(fair),
            None if p_fair is None else _q(p_fair),
            _pct_change(fair, p_fair),
            as_of,
        ),
        _row(
            "price",
            "Market price (last close)",
            "price",
            _q(price),
            None if p_price is None else _q(p_price),
            _pct_change(price, p_price),
            as_of,
            "stored daily close",
        ),
    ]
    if upside is not None:
        rows.append(
            _row(
                "upside",
                "Fair value vs price",
                "pct",
                _pct(upside),
                None if p_upside is None else _pct(p_upside),
                _pts_change(upside, p_upside),
                as_of,
            )
        )
    for key, label, cur, old in (
        ("wacc", "WACC", a.wacc, p_wacc),
        ("terminal_growth", "Terminal growth", a.terminal_g, p_tg),
    ):
        rows.append(
            _row(
                key,
                label,
                "pct",
                _pct(cur),
                None if old is None else _pct(old),
                _pts_change(cur, old),
                as_of,
            )
        )
    share_row = _row(
        "terminal_share",
        "Terminal value share",
        "pct",
        "0",
        None,
        None,
        as_of,
    )
    if share is None:
        share_row["current"] = unavailable_val("total present value is zero")
    else:
        share_row["current"] = ok_val(_pct(share), SOURCE, as_of)
    rows.append(share_row)
    body = {
        "rows": rows,
        "run_id": str(b.run.id),
        "prior_run_id": None if prior is None else str(prior.id),
        "engine_version": res.engine_version,
        "as_of": as_of,
    }
    return ok_val(body, SOURCE, as_of)


@router.get("/{instrument_id}/belief", response_model=Val[dict])
def belief(instrument_id: int, session: SessionDep) -> dict:
    b = _bundle(session, instrument_id)
    if not isinstance(b, Bundle):
        return b
    if b.belief is None:
        return unavailable_val("too few scenario draws were accepted by the engine")
    as_of = iso(b.run.run_ts)
    bl, a = b.belief, b.assumptions
    price = a.price
    body = {
        "p10": ok_val(_q(bl.p10), SOURCE, as_of),
        "p50": ok_val(_q(bl.p50), SOURCE, as_of),
        "p90": ok_val(_q(bl.p90), SOURCE, as_of),
        "price": ok_val(_q(price), "stored daily close", as_of)
        if price is not None
        else unavailable_val("no price stored"),
        "fair_value": ok_val(_q(b.result.per_share.value), SOURCE, as_of),
        "density": [[_q(x), _q(y, "0.00000001")] for x, y in bl.density],
        "draws": f"{bl.draws} scenario draws (independent, not calibrated)",
        "run_at": as_of,
        "as_of": as_of,
    }
    return ok_val(body, "scenario draws priced by erp_engine", as_of)


def _audit_row(
    key: str,
    label: str,
    value: Val,
    delta: str | None,
    status: str,
    reason: str | None = None,
    as_of: str = "",
) -> dict:
    return {
        "key": key,
        "label": label,
        "value": value,
        "delta_vs_engine": None if delta is None else ok_val(delta, SOURCE, as_of),
        "status": status,
        "reason": reason,
    }


@router.get("/{instrument_id}/audit", response_model=Val[dict])
def audit(instrument_id: int, session: SessionDep) -> dict:
    b = _bundle(session, instrument_id)
    if not isinstance(b, Bundle):
        return b
    as_of = iso(b.run.run_ts)
    res, a = b.result, b.assumptions
    fair = res.per_share.value
    rows = [
        _audit_row(
            "engine",
            "Engine fair value / share",
            ok_val(_q(fair), SOURCE, as_of),
            None,
            "PASS",
            as_of=as_of,
        ),
        _audit_row(
            "oracle",
            "Oracle (dcf_core)",
            unavailable_val("dcf_core is a test oracle only (D8); never run here"),
            None,
            "N/A",
            "checked in CI against the engine on shared cases",
            as_of,
        ),
    ]
    if b.belief is not None:
        inside = b.belief.p10 <= fair <= b.belief.p90
        rows.append(
            _audit_row(
                "belief_median",
                "Belief median",
                ok_val(_q(b.belief.p50), SOURCE, as_of),
                None if fair == 0 else _pct(b.belief.p50 / fair - 1),
                "PASS" if inside else "WARN",
                None if inside else "engine value is outside the 10-90% scenario band",
                as_of,
            )
        )
    else:
        rows.append(
            _audit_row(
                "belief_median",
                "Belief median",
                unavailable_val("no scenario band"),
                None,
                "N/A",
                as_of=as_of,
            )
        )
    prior = b.prior
    if prior is None or prior.per_share is None:
        rows.append(
            _audit_row(
                "prior",
                "Prior run",
                unavailable_val("no earlier stored run"),
                None,
                "N/A",
                as_of=as_of,
            )
        )
    else:
        change = None if prior.per_share == 0 else fair / prior.per_share - 1
        prior_accessions = set((prior.inputs or {}).get("accessions", []))
        new_filing = set(b.accessions) != prior_accessions
        flagged = change is not None and abs(change) > AUDIT_VS_PRIOR and not new_filing
        rows.append(
            _audit_row(
                "prior",
                "Prior run",
                ok_val(_q(prior.per_share), SOURCE, iso(prior.run_ts)),
                None if change is None else _pct(change),
                "WARN" if flagged else "PASS",
                "changed more than 10% with no new filing" if flagged else None,
                as_of,
            )
        )
    share = _terminal_share(res)
    rows.append(
        _audit_row(
            "terminal_share",
            "Terminal value share",
            unavailable_val("total present value is zero")
            if share is None
            else ok_val(_pct(share), SOURCE, as_of),
            None,
            "WARN" if share is None or share > TERMINAL_SHARE_WARN else "PASS",
            "terminal value share is undefined: total present value is zero"
            if share is None
            else "terminal value above 75% of the total"
            if share > TERMINAL_SHARE_WARN
            else None,
            as_of,
        )
    )
    for check in res.validation.checks:
        rows.append(
            _audit_row(
                f"engine_{check.code}",
                f"Engine check: {check.code}",
                ok_val(check.message, SOURCE, as_of),
                None,
                "WARN" if check.severity.value in ("warning", "error") else "PASS",
                check.message,
                as_of,
            )
        )
    for flag in a.flags:
        rows.append(
            _audit_row(
                f"input_{flag}",
                f"Input assumption: {flag}",
                ok_val(flag, "assumption", as_of),
                None,
                "WARN",
                "a default was used where the source had no value",
                as_of,
            )
        )
    rows.append(_restatement_row(session, instrument_id, as_of))
    return ok_val({"rows": rows, "as_of": as_of}, SOURCE, as_of)


def _restatement_row(session, instrument_id: int, as_of: str) -> dict:
    key, label = "xbrl_restatements", "XBRL restatements"
    na = unavailable_val("no SEC facts stored")
    if session is None:
        return _audit_row(key, label, na, None, "N/A", "no database session", as_of)
    inst = session.get(Instrument, instrument_id)
    cik = None if inst is None else resolve_cik(session, inst)[0]
    if cik is None or not sec_restatements.has_sec_facts(session, cik):
        return _audit_row(key, label, na, None, "N/A", "no SEC facts to compare", as_of)
    n = sum(1 for r in sec_restatements.load(session, cik) if r.material)
    return _audit_row(
        key,
        label,
        ok_val(str(n), sec_restatements.SOURCE, as_of),
        None,
        "WARN" if n else "PASS",
        f"{n} material filing-over-filing revision(s) in reported facts" if n else None,
        as_of,
    )


@router.get("/{instrument_id}/signals", response_model=Val[dict])
def signals(instrument_id: int, session: SessionDep) -> dict:
    """Confluence: scored signal families with agreement (valuation/confluence.py).

    Each family's score comes from the engine value, the stored band, or stored closes.
    A family with no data is shown as unavailable and left out of the verdict.
    """
    b = _bundle(session, instrument_id)
    if not isinstance(b, Bundle):
        return b
    as_of = iso(b.run.run_ts)
    a = b.assumptions
    px = closes(session, b.instrument.id, limit=260)
    scored: list[confluence.Family] = []
    families: list[dict] = []

    def add(key: str, label: str, value, score, rule: str) -> None:
        status = confluence.status_of(score) if score is not None else "N/A"
        scored.append(confluence.Family(key, score))
        families.append(
            {
                "family": key,
                "label": label,
                "value": value,
                "status": status,
                "score": _q(score) if score is not None else None,
                "detail": {"rule": rule},
            }
        )

    if a.price:
        gap = b.result.per_share.value / a.price - 1
        add(
            "valuation",
            "DCF gap vs price",
            ok_val(_pct(gap), SOURCE, as_of),
            confluence.valuation_score(gap),
            "score = fair value vs price, a 50% gap is a full score",
        )
        if b.belief is not None:
            add(
                "belief",
                "Price vs scenario band",
                ok_val(_q(a.price), "stored daily close", as_of),
                confluence.belief_score(
                    a.price, b.belief.p10, b.belief.p50, b.belief.p90
                ),
                "score = where the price sits in p10 to p90, median-centred",
            )
    if len(px) >= runner.TREND_DAYS:
        avg = sum(px[-runner.TREND_DAYS :], D(0)) / runner.TREND_DAYS
        dist = px[-1] / avg - 1
        add(
            "trend",
            "Price vs 200-day average",
            ok_val(_pct(dist), "stored daily closes", as_of),
            confluence.trend_score(dist),
            "score = distance from the 200-day average, a 10% move is a full score",
        )
    else:
        families.append(
            {
                "family": "trend",
                "label": "Price vs 200-day average",
                "value": unavailable_val("fewer than 200 stored daily closes"),
                "status": "N/A",
            }
        )
    if len(px) >= 252 and px[-252] != 0:
        ret = px[-21] / px[-252] - 1
        add(
            "momentum",
            "12-1 month momentum",
            ok_val(_pct(ret), "stored daily closes", as_of),
            confluence.momentum_score(ret),
            "score = return from 12 months ago to 1 month ago; 25% is a full score",
        )
    else:
        families.append(
            {
                "family": "momentum",
                "label": "12-1 month momentum",
                "value": unavailable_val("fewer than 252 stored daily closes"),
                "status": "N/A",
            }
        )
    v = confluence.combine(scored)
    body = {
        "families": families,
        "verdict": {
            "family": "verdict",
            "label": "Confluence verdict",
            "value": ok_val(
                f"{v.scored} of {v.total} families scored; agreement "
                f"{_pct(v.agreement) if v.agreement is not None else 'n/a'}",
                "signals",
                as_of,
            ),
            "status": v.verdict,
            "detail": {
                "rule": "LONG or SHORT needs a weighted score past 0.25 and at least "
                "67% of scored families pointing the same way; fewer than 2 scored "
                "families is INSUFFICIENT DATA",
                "composite": _q(v.composite) if v.composite is not None else None,
            },
        },
        "as_of": as_of,
    }
    return ok_val(body, "signals", as_of)


# ------------------------------------------------------------------ what-if
INPUTS: list[tuple[str, str, str, str]] = [
    ("risk_free", "Risk-free rate", "pct", "rf"),
    ("beta", "Beta (adjusted)", "x", "beta"),
    ("erp", "Equity risk premium", "pct", "erp"),
    ("credit_spread", "Credit spread over risk-free", "pct", "spread"),
    ("growth", "Year-1 revenue growth", "pct", "growth0"),
    ("ebit_margin", "Operating margin", "pct", "ebit_margin"),
    ("tax_rate", "Tax rate", "pct", "tax"),
    ("da_pct", "D&A % of revenue", "pct", "da_pct"),
    ("capex_pct", "Capex % of revenue", "pct", "capex_pct"),
    ("nwc_pct", "Net working capital % of revenue", "pct", "nwc_pct"),
    ("terminal_growth", "Terminal growth", "pct", "terminal_g"),
]


@router.get("/{instrument_id}/sensitivity", response_model=Val[dict])
def sensitivity(instrument_id: int, session: SessionDep) -> dict:
    """Fair value per share over WACC x terminal growth, one engine run per cell."""
    b = _bundle(session, instrument_id)
    if not isinstance(b, Bundle):
        return b
    as_of = iso(b.run.run_ts)
    g = sensitivity_grid.grid(b.assumptions, b.today, runner.run)
    cells = [
        [
            unavailable_val("engine refused these inputs")
            if v is None
            else ok_val(_q(v), SOURCE, as_of)
            for v in row
        ]
        for row in g.cells
    ]
    values = [v for row in g.cells for v in row if v is not None]
    body = {
        "range_low": None if not values else _q(min(values)),
        "range_high": None if not values else _q(max(values)),
        "wacc": [_pct(w) for w in g.wacc],
        "terminal_growth": [_pct(t) for t in g.terminal_growth],
        "cells": cells,
        "base_wacc": _pct(g.base_wacc),
        "base_terminal_growth": _pct(g.base_terminal_growth),
        "as_of": as_of,
    }
    return ok_val(body, SOURCE, as_of)


@router.get("/{instrument_id}/whatif/defaults", response_model=Val[dict])
def whatif_defaults(instrument_id: int, session: SessionDep) -> dict:
    b = _bundle(session, instrument_id)
    if not isinstance(b, Bundle):
        return b
    as_of = iso(b.run.run_ts)
    inputs = [
        {
            "key": key,
            "label": label,
            "value": _q(getattr(b.assumptions, attr), "0.0001"),
            "unit": unit,
        }
        for key, label, unit, attr in INPUTS
    ]
    # The engine's yearly values per path driver: the starting point for dragging.
    paths = {
        key: [_q(v, "0.0001") for v in values]
        for key, values in runner.default_paths(b.assumptions).items()
    }
    return ok_val({"inputs": inputs, "paths": paths, "as_of": as_of}, SOURCE, as_of)


class WhatIfBody(BaseModel):
    mode: str = "full"
    inputs: dict[str, str]
    # Optional yearly drivers: one decimal per forecast year, keyed by driver.
    paths: dict[str, list[str]] | None = None


def _parse_paths(raw: dict[str, list[str]] | None) -> dict[str, list[D]] | None:
    if not raw:
        return None
    out: dict[str, list[D]] = {}
    for key, values in raw.items():
        if key not in runner.PATH_KEYS:
            raise HTTPException(422, f"unknown driver path {key}")
        if len(values) != FORECAST_YEARS:
            raise HTTPException(422, f"{key} needs {FORECAST_YEARS} yearly values")
        parsed: list[D] = []
        for raw_value in values:
            try:
                value = D(raw_value.strip())
            except InvalidOperation:
                raise HTTPException(
                    422, f"{key} has a value that is not a decimal"
                ) from None
            if not value.is_finite():
                raise HTTPException(422, f"{key} has a value that is not finite")
            parsed.append(value)
        out[key] = parsed
    return out


def _parse(body: WhatIfBody) -> dict[str, D]:
    known = {key for key, *_ in INPUTS}
    out: dict[str, D] = {}
    for key, raw in body.inputs.items():
        if key not in known:
            raise HTTPException(422, f"unknown input {key}")
        try:
            value = D(raw.strip())
        except InvalidOperation:
            raise HTTPException(422, f"{key} is not a decimal number") from None
        if not value.is_finite():
            raise HTTPException(422, f"{key} is not finite")
        out[key] = value
    return out


def _result_unavailable(reason: str, as_of: str) -> dict:
    return {
        "wacc": unavailable_val(reason),
        "fair_value": unavailable_val(reason),
        "enterprise_value": unavailable_val(reason),
        "rows": [],
        "as_of": as_of,
    }


@router.post("/{instrument_id}/whatif")
def whatif(instrument_id: int, body: WhatIfBody, session: SessionDep) -> dict:
    if body.mode not in ("full", "wacc"):
        raise HTTPException(422, "mode must be full or wacc")
    values = _parse(body)
    b = _bundle(session, instrument_id)
    now = _now().isoformat()
    if not isinstance(b, Bundle):
        return _result_unavailable(b["reason"], now)
    a = b.assumptions
    attrs = {key: attr for key, _l, _u, attr in INPUTS}
    changes = {attrs[k]: v for k, v in values.items()}
    a = a.with_overrides(**changes)
    as_of = iso(b.run.run_ts)
    try:
        market_cap = (a.price or D(0)) * a.shares
        ke, wacc, _flags = capm_wacc(
            a.rf, a.beta, a.erp, a.spread, a.tax, market_cap, a.debt
        )
        a = a.with_overrides(ke=ke, wacc=wacc)
        wacc_val = ok_val(_pct(wacc), "erp_engine WACC", as_of)
        if body.mode == "wacc":
            reason = "WACC preview only"
            return {
                "wacc": wacc_val,
                "fair_value": unavailable_val(reason),
                "enterprise_value": unavailable_val(reason),
                "rows": [],
                "as_of": as_of,
            }
        res = runner.run(a, b.today, trace=False, paths=_parse_paths(body.paths))
    except EngineError as exc:
        return _result_unavailable(f"engine refused the inputs: {exc}", as_of)
    first_year = a.balance_sheet_date.year
    rows = [
        {
            "year": str(first_year + i + 1),
            "fcf": ok_val(_q(flow / MILLION, "0.0001"), SOURCE, as_of),
            "pv": ok_val(_q(pv / MILLION, "0.0001"), SOURCE, as_of),
        }
        for i, (flow, pv) in enumerate(zip(res.flows, res.present_values, strict=False))
    ]
    return {
        "wacc": wacc_val,
        "fair_value": ok_val(_q(res.per_share.value), SOURCE, as_of),
        "enterprise_value": ok_val(
            _q(res.primary.value / MILLION, "0.0001"), SOURCE, as_of
        ),
        "rows": rows,
        "as_of": as_of,
    }


HISTORY_KEYS = (
    "revenue",
    "ebit",
    "pretax",
    "tax",
    "da",
    "capex",
    "cash",
    "cost_of_revenue",
    "gross_profit",
    "rd",
    "sga",
    "net_income",
    "interest_expense",
    "cfo",
    "cfi",
    "cff",
    "buybacks",
    "dividends",
    "sti",
    "current_assets",
    "current_liabilities",
    "debt_current",
    "debt_noncurrent",
    "commercial_paper",
    "total_assets",
    "total_liabilities",
    "equity",
)

# Statements as charted, each in its statement order (income statement top to bottom).
STATEMENTS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "Income statement",
        (
            ("revenue", "Revenue"),
            ("cost_of_revenue", "Cost of revenue"),
            ("gross_profit", "Gross profit"),
            ("rd", "Research and development"),
            ("sga", "Selling, general and administrative"),
            ("ebit", "Operating income (EBIT)"),
            ("interest_expense", "Interest expense"),
            ("pretax", "Pre-tax income"),
            ("tax", "Income tax"),
            ("net_income", "Net income"),
        ),
    ),
    (
        "Cash flow",
        (
            ("da", "Depreciation and amortisation"),
            ("cfo", "Operating cash flow"),
            ("capex", "Capital expenditure"),
            ("cfi", "Investing cash flow"),
            ("cff", "Financing cash flow"),
            ("buybacks", "Share buybacks"),
            ("dividends", "Dividends paid"),
        ),
    ),
    (
        "Balance sheet",
        (
            ("cash", "Cash and equivalents"),
            ("sti", "Short-term investments"),
            ("current_assets", "Current assets"),
            ("total_assets", "Total assets"),
            ("current_liabilities", "Current liabilities"),
            ("debt_current", "Debt, current"),
            ("debt_noncurrent", "Debt, non-current"),
            ("commercial_paper", "Commercial paper"),
            ("total_liabilities", "Total liabilities"),
            ("equity", "Shareholders' equity"),
        ),
    ),
)


def _history_points(session: SessionDep, instrument_id: int, key: str):
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    cik, problem = resolve_cik(session, inst)
    if cik is None:
        return None, unavailable_val(problem or "no CIK available")
    # Ten years of history for the 10-year CAGR; the valuation keeps its own five.
    years = annual_history(session, cik, max_years=11)
    points = []
    for y in years:
        item = y.items.get(key)
        points.append(
            {
                "year": y.end.isoformat(),
                "value": None if item is None else str(item.value),
                "tag": None if item is None else item.tag,
                "accession": None if item is None else item.accession,
            }
        )
    return points, None


@router.get("/{instrument_id}/statements/history", response_model=Val[dict])
def statements_history(instrument_id: int, session: SessionDep) -> dict:
    """Filing line items by statement, oldest first, in USD millions.

    A line the filings do not report for a year is null. Feeds the DCF statement charts.
    """
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    cik, problem = resolve_cik(session, inst)
    if cik is None:
        return unavailable_val(problem or "no CIK available")
    years = sorted(annual_history(session, cik, max_years=11), key=lambda y: y.end)
    statements = []
    for name, lines in STATEMENTS:
        items = []
        for key, label in lines:
            points = []
            for y in years:
                v = y.get(key)
                points.append(
                    {
                        "year": y.end.isoformat(),
                        "value": None
                        if v is None
                        else str((v / MILLION).quantize(Decimal("0.1"))),
                    }
                )
            values = [Decimal(pt["value"]) for pt in points if pt["value"] is not None]
            items.append(
                {"key": key, "label": label, "points": points, "band": band(values)}
            )
        statements.append({"name": name, "items": items})
    as_of = dt.datetime.now(dt.UTC).isoformat()
    return ok_val(
        {"statements": statements, "unit": "USD m", "as_of": as_of},
        "SEC companyfacts",
        as_of,
    )


@router.get("/{instrument_id}/inputs/{key}/history", response_model=Val[dict])
def input_history(instrument_id: int, key: str, session: SessionDep) -> dict:
    """Annual history of one filing-derived input, newest first (spec 12)."""
    if key not in HISTORY_KEYS:
        raise HTTPException(status_code=404, detail=f"no history for input {key}")
    points, problem = _history_points(session, instrument_id, key)
    if problem is not None:
        return problem
    return ok_val({"key": key, "points": points}, "SEC companyfacts", None)


@router.get("/{instrument_id}/inputs/{key}/cagr", response_model=Val[dict])
def input_cagr(
    instrument_id: int,
    key: str,
    session: SessionDep,
    windows: str = "3,5,10",
    default: int = DEFAULT_WINDOW,
) -> dict:
    """CAGR over 3, 5 and 10 years from the annual history (spec 12)."""
    if key not in HISTORY_KEYS:
        raise HTTPException(status_code=404, detail=f"no history for input {key}")
    try:
        wanted = [int(w) for w in windows.split(",") if w.strip()]
    except ValueError:
        raise HTTPException(
            status_code=422, detail="windows must be integers"
        ) from None
    if any(w not in WINDOWS for w in wanted) or default not in WINDOWS:
        raise HTTPException(status_code=422, detail="windows must be 3, 5 or 10")
    points, problem = _history_points(session, instrument_id, key)
    if problem is not None:
        return problem
    series = [
        (
            dt.date.fromisoformat(p["year"]),
            None if p["value"] is None else Decimal(p["value"]),
        )
        for p in points
    ]
    out = []
    for w in wanted:
        rate, base_year = cagr(series, w)
        out.append(
            {
                "years": w,
                "cagr": None
                if rate is None
                else format(rate.quantize(Decimal("0.000001")), "f"),
                # Percent units for display, so the browser does no arithmetic.
                "cagr_pct": None
                if rate is None
                else format((rate * 100).quantize(Decimal("0.01")), "f"),
                "base_year": base_year,
                "status": "ok" if rate is not None else "unavailable",
                "reason": None if rate is not None else f"not enough {w}Y history",
            }
        )
    return ok_val(
        {"key": key, "windows": out, "default_years": default}, "SEC companyfacts", None
    )


class ForecastPreviewBody(BaseModel):
    """Scalar overrides from the input graphs (spec 12, slice 2). Nothing is stored."""

    overrides: dict[str, str]


@router.post("/{instrument_id}/forecast/preview")
def forecast_preview(
    instrument_id: int, body: ForecastPreviewBody, session: SessionDep
) -> dict:
    """Fair value with the given inputs changed, and the change against the stored run.

    Same engine call as the what-if route. The stored fair value is the baseline.
    Returns the preview and delta, both from erp_engine; nothing is written.
    """
    b = _bundle(session, instrument_id)
    if not isinstance(b, Bundle):
        return b
    base = b.result.per_share.value
    preview = whatif(
        instrument_id, WhatIfBody(mode="full", inputs=body.overrides), session
    )
    fv = preview.get("fair_value") or {}
    if fv.get("status") != "ok":
        return {
            "status": "unavailable",
            "reason": fv.get("reason") or "preview unavailable",
        }
    value = D(fv["value"])
    delta = (value / base - 1) * 100 if base else None
    as_of = iso(b.run.run_ts)
    return ok_val(
        {
            "fair_value": str(value.quantize(D("0.0001"))),
            "baseline": str(base.quantize(D("0.0001"))),
            "delta_pct": None if delta is None else str(delta.quantize(D("0.0001"))),
            "stored": False,
        },
        "erp_engine",
        as_of,
    )


@router.get("/{instrument_id}/inputs/{key}/distribution", response_model=Val[dict])
def input_distribution(
    instrument_id: int, key: str, session: SessionDep, value: str | None = None
) -> dict:
    """Own-history distribution of one input, with an optional value's percentile.

    Peer histograms wait for the peer set (spec 12). Under five years of history is
    unavailable, never a thin chart.
    """
    if key not in HISTORY_KEYS:
        raise HTTPException(status_code=404, detail=f"no history for input {key}")
    points, problem = _history_points(session, instrument_id, key)
    if problem is not None:
        return problem
    values = [Decimal(p["value"]) for p in points if p["value"] is not None]
    if len(values) < MIN_SELF_HISTORY:
        return unavailable_val(
            f"Not enough history for a self histogram "
            f"({len(values)} of {MIN_SELF_HISTORY} years)"
        )
    probe = None
    if value is not None:
        try:
            probe = Decimal(value.strip())
        except InvalidOperation:
            raise HTTPException(
                status_code=422, detail="value is not a decimal"
            ) from None
    bins = [
        {"lo": format(lo, "f"), "hi": format(hi, "f"), "count": n}
        for lo, hi, n in histogram(values)
    ]
    pct = percentile_rank(values, probe) if probe is not None else None
    return ok_val(
        {
            "key": key,
            "bins": bins,
            "n": len(values),
            "scope": "self",
            "percentile": None
            if pct is None
            else format(pct.quantize(Decimal("0.1")), "f"),
        },
        "SEC companyfacts",
        None,
    )
