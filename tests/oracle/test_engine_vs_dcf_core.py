"""Cross-check gate: erp_engine vs dcf_core (test oracle only).

dcf_core (packages/dcf-oracle, dcf-core v0.2.0) is a float implementation kept as an
independent check. Only tests import it; app code may not (import-linter contract in
pyproject.toml). See docs/spec/04-engines-and-analytics.md, "dcf_core as test oracle".

Shared cases are end-of-period, no stub period, Gordon terminal value (simple form) and
plain FCFF. The forecast is driven by the same operating drivers through both models.
Relative tolerance is 1e-6 on enterprise value and on implied value per share.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest
from dcf_core.forecast import forecast_ufcf
from dcf_core.valuation import calculate_dcf
from erp_engine.api import run_valuation
from erp_engine.core.timeline import Convention
from erp_engine.inputs import (
    Bridge,
    Method,
    Operating,
    Shares,
    Terminal,
    TerminalForm,
    ValuationInputs,
    YearDrivers,
)

REL_TOL = 1e-6
BALANCE_SHEET_DATE = date(2024, 12, 31)


@dataclass(frozen=True)
class Case:
    name: str
    revenue_0: float
    growth: tuple[float, ...]
    ebit_margin: tuple[float, ...]
    tax_rate: tuple[float, ...]
    da_pct: tuple[float, ...]
    capex_pct: tuple[float, ...]
    nwc_pct: tuple[float, ...]
    wacc: float
    terminal_growth: float
    debt: float
    cash: float
    shares: float


def _uniform(n: int, value: float) -> tuple[float, ...]:
    return (value,) * n


SHARED_CASES = [
    Case(
        "baseline_three_year",
        1000.0,
        (0.10, 0.08, 0.06),
        _uniform(3, 0.20),
        _uniform(3, 0.25),
        _uniform(3, 0.05),
        _uniform(3, 0.07),
        _uniform(3, 0.10),
        0.10,
        0.02,
        400.0,
        150.0,
        100.0,
    ),
    Case(
        "five_year_moderate_growth",
        2500.0,
        (0.05, 0.05, 0.04, 0.04, 0.03),
        _uniform(5, 0.15),
        _uniform(5, 0.21),
        _uniform(5, 0.04),
        _uniform(5, 0.05),
        _uniform(5, 0.08),
        0.09,
        0.025,
        900.0,
        300.0,
        250.0,
    ),
    Case(
        "high_growth_levered",
        800.0,
        (0.20, 0.15),
        _uniform(2, 0.25),
        _uniform(2, 0.25),
        _uniform(2, 0.03),
        _uniform(2, 0.06),
        _uniform(2, 0.12),
        0.12,
        0.03,
        1200.0,
        50.0,
        80.0,
    ),
    Case(
        "capex_heavy_negative_fcf_years",
        1500.0,
        (0.04, 0.04, 0.04, 0.04),
        _uniform(4, 0.12),
        _uniform(4, 0.25),
        _uniform(4, 0.05),
        _uniform(4, 0.22),
        _uniform(4, 0.10),
        0.08,
        0.02,
        300.0,
        100.0,
        120.0,
    ),
    Case(
        "single_year_horizon",
        1000.0,
        (0.04,),
        _uniform(1, 0.18),
        _uniform(1, 0.25),
        _uniform(1, 0.05),
        _uniform(1, 0.07),
        _uniform(1, 0.10),
        0.10,
        0.02,
        0.0,
        500.0,
        100.0,
    ),
    Case(
        "wacc_close_to_growth",
        1200.0,
        (0.03, 0.03, 0.03),
        _uniform(3, 0.22),
        _uniform(3, 0.20),
        _uniform(3, 0.04),
        _uniform(3, 0.05),
        _uniform(3, 0.09),
        0.06,
        0.04,
        200.0,
        200.0,
        90.0,
    ),
    Case(
        "varying_drivers_net_cash",
        3000.0,
        (0.07, 0.02, 0.09, 0.03),
        (0.10, 0.14, 0.18, 0.16),
        (0.21, 0.21, 0.23, 0.23),
        (0.03, 0.04, 0.05, 0.05),
        (0.04, 0.06, 0.08, 0.05),
        (0.11, 0.12, 0.11, 0.10),
        0.085,
        0.02,
        0.0,
        900.0,
        400.0,
    ),
]

# Cases the two models define differently. They are excluded, not loosened, and each
# exclusion carries its reason. Excluded cases are never run through the gate.
EXCLUDED_CASES = {
    "tax_on_losses": (
        "dcf_core gives no tax credit on losses (nopat = ebit - max(ebit, 0) * tax). "
        "The engine's treatment of negative EBIT is a separate rule, so such cases are "
        "not compared."
    ),
    "stub_period": (
        "Stub periods are an engine feature (Mode A/B). dcf_core has no stub period."
    ),
    "mid_period": (
        "Mid-year discounting is outside the end-of-period gate. dcf_core discounts "
        "the terminal value from the end of the final year; the engine's mid-period "
        "rules differ."
    ),
    "opening_working_capital_v2": (
        "dcf_core v2 uses a different opening-year working capital convention. The "
        "vendored v2 copy is dropped (C2). v0.2.0 is used, and the opening NWC is set "
        "to match it in _engine_inputs."
    ),
}


def _engine_inputs(case: Case) -> ValuationInputs:
    years = tuple(
        YearDrivers(
            Decimal(str(case.growth[i])),
            Decimal(str(case.ebit_margin[i])),
            Decimal(str(case.tax_rate[i])),
            Decimal(str(case.da_pct[i])),
            Decimal(str(case.capex_pct[i])),
            Decimal(str(case.nwc_pct[i])),
        )
        for i in range(len(case.growth))
    )
    # dcf_core opens NWC at the year-1 share of starting revenue. The engine opening
    # balance uses the same figure.
    nwc_0 = Decimal(str(case.nwc_pct[0])) * Decimal(str(case.revenue_0))
    return ValuationInputs(
        method=Method.FCFF,
        currency="USD",
        balance_sheet_date=BALANCE_SHEET_DATE,
        valuation_date=BALANCE_SHEET_DATE,
        convention=Convention.END_OF_PERIOD,
        operating=Operating(Decimal(str(case.revenue_0)), nwc_0, years),
        terminal=Terminal(TerminalForm.SIMPLE, Decimal(str(case.terminal_growth))),
        shares=Shares(Decimal(str(case.shares)), BALANCE_SHEET_DATE),
        discount_rates=(Decimal(str(case.wacc)),),
        bridge=Bridge(cash=Decimal(str(case.cash)), debt=Decimal(str(case.debt))),
    )


def _rel(a: float, b: float) -> float:
    return abs(a - b) / max(abs(b), 1e-12)


@pytest.mark.parametrize("case", SHARED_CASES, ids=lambda c: c.name)
def test_engine_matches_dcf_core_end_of_period(case: Case) -> None:
    engine = run_valuation(_engine_inputs(case))

    ufcf = forecast_ufcf(
        case.revenue_0,
        list(case.growth),
        list(case.ebit_margin),
        list(case.tax_rate),
        list(case.da_pct),
        list(case.capex_pct),
        list(case.nwc_pct),
    )
    oracle = calculate_dcf(
        ufcfs=ufcf,
        wacc=case.wacc,
        terminal_growth=case.terminal_growth,
        debt=case.debt,
        cash=case.cash,
        shares_outstanding=case.shares,
        mid_year=False,
    )

    ev_engine = float(engine.primary.value)
    ps_engine = float(engine.per_share.value)
    assert _rel(ev_engine, oracle["enterprise_value"]) <= REL_TOL
    assert _rel(ps_engine, oracle["implied_share_price"]) <= REL_TOL


def test_shared_case_count_meets_minimum() -> None:
    assert len(SHARED_CASES) >= 6


def test_every_exclusion_has_a_written_reason() -> None:
    assert EXCLUDED_CASES
    assert all(reason.strip() for reason in EXCLUDED_CASES.values())
