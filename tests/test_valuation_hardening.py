"""Hardening of the deterministic valuation inputs (CapEx sign, credit spread, diluted
share cross-check, opening balance sheet). Pure tests: no database."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal as D

from erp_engine.api import run_valuation
from erp_engine.inputs import Operating, ValuationInputs

from app.api.valuation import runner
from app.api.valuation.assumptions import (
    CREDIT_SPREAD,
    DEFAULT_SPREAD_TABLE,
    derive,
)
from app.api.valuation.history import Item, Year
from tests.test_valuation_inputs import MARKET, SHARES, TODAY, _years

BASE_YEAR = dt.date(2026, 9, 30)


def _with(latest_extra: dict, capex: int | None = None) -> list[Year]:
    years = _years()
    for key, value in latest_extra.items():
        years[0].items[key] = Item(D(value), f"us-gaap:{key}", "0000000000-00-000001")
    if capex is not None:
        years[0].items["capex"] = Item(
            D(capex), "us-gaap:Capex", "0000000000-00-000001"
        )
    return years


def test_negative_capex_is_normalized_and_flagged() -> None:
    years = _with({}, capex=-40)
    a = derive(years, SHARES, MARKET, TODAY)
    assert a.capex_pct >= 0
    assert "capex_sign_normalized" in a.flags
    note = next(n for n in a.notes if n.key == "capex_pct")
    assert "|capex|" in note.rule


def test_positive_capex_is_not_flagged() -> None:
    a = derive(_years(), SHARES, MARKET, TODAY)
    assert "capex_sign_normalized" not in a.flags


def test_spread_from_interest_coverage() -> None:
    # EBIT 250 / interest 50 = 5.00x; the 4.25x row applies (1.50%)
    years = _with({"interest_expense": 50, "ebit": 250})
    a = derive(years, SHARES, MARKET, TODAY)
    assert a.spread == D("0.0150")
    assert "spread_defaulted" not in a.flags
    spread_note = next(n for n in a.notes if n.key == "spread")
    assert "5.00x" in spread_note.rule


def test_spread_falls_back_when_interest_missing_or_ebit_negative() -> None:
    a = derive(_with({}), SHARES, MARKET, TODAY)  # no interest reported
    assert a.spread == CREDIT_SPREAD
    assert "spread_defaulted" in a.flags
    b = derive(_with({"interest_expense": 50, "ebit": -10}), SHARES, MARKET, TODAY)
    assert b.spread == CREDIT_SPREAD
    assert "spread_defaulted" in b.flags


def test_spread_table_is_ascending() -> None:
    mins = [m for m, _ in DEFAULT_SPREAD_TABLE]
    assert mins == sorted(mins) and len(set(mins)) == len(mins)


def test_diluted_cross_check_reaches_engine_shares() -> None:
    a = derive(_years(), SHARES, MARKET, TODAY, reported_diluted_shares=D(120))
    inputs = runner.engine_inputs(a, TODAY)
    assert inputs.shares.reported_diluted_weighted == D(120)
    unset = runner.engine_inputs(derive(_years(), SHARES, MARKET, TODAY), TODAY)
    assert unset.shares.reported_diluted_weighted is None


def test_opening_lines_wired_into_operating() -> None:
    a = derive(_years(), SHARES, MARKET, TODAY)
    op = runner.engine_inputs(a, TODAY).operating
    assert op.debt_0 == a.debt
    assert op.cost_of_debt == a.rf + a.spread
    assert op.cash_0 == a.cash
    # Opening NWC basis is unchanged, so FCFF is unaffected by the opening lines.
    assert op.nwc_0 == a.revenue_0 * a.nwc_pct


def test_fcff_unchanged_by_interest_and_opening_lines() -> None:
    a = derive(_years(), SHARES, MARKET, TODAY)
    base = runner.engine_inputs(a, TODAY)
    plain = Operating(
        revenue_0=base.operating.revenue_0,
        nwc_0=base.operating.nwc_0,
        years=base.operating.years,
    )
    stripped: ValuationInputs = replace(base, operating=plain)
    assert (
        run_valuation(base, trace=False).per_share.value
        == run_valuation(stripped, trace=False).per_share.value
    )
