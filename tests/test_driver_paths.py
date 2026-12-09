"""Per-year driver paths: the default is unchanged; a path overrides per year."""

import datetime as dt
from decimal import Decimal as D

import pytest

from app.api.valuation.assumptions import FORECAST_YEARS, Assumptions
from app.api.valuation.runner import default_paths, engine_inputs

A = Assumptions(
    revenue_0=D(1000),
    growth0=D("0.08"),
    terminal_g=D("0.02"),
    ebit_margin=D("0.20"),
    tax=D("0.21"),
    da_pct=D("0.04"),
    capex_pct=D("0.05"),
    nwc_pct=D("0.10"),
    rf=D("0.04"),
    beta=D("1"),
    erp=D("0.05"),
    spread=D("0.01"),
    ke=D("0.09"),
    wacc=D("0.085"),
    cash=D(100),
    debt=D(200),
    shares=D(10),
    shares_date=dt.date(2026, 1, 1),
    balance_sheet_date=dt.date(2025, 12, 31),
    price=D(50),
)
TODAY = dt.date(2026, 6, 1)


def test_default_growth_fades_from_year_one_to_terminal():
    growth = default_paths(A)["growth"]
    assert len(growth) == FORECAST_YEARS
    assert growth[0] == A.growth0 and growth[-1] == A.terminal_g


def test_no_path_gives_the_same_years_as_before():
    years = engine_inputs(A, TODAY).operating.years
    assert years[0].growth == A.growth0
    assert all(y.ebit_margin == A.ebit_margin for y in years)


def test_a_path_overrides_only_its_driver_per_year():
    path = [D("0.10"), D("0.09"), D("0.08"), D("0.07"), D("0.06")]
    years = engine_inputs(A, TODAY, {"growth": path}).operating.years
    assert [y.growth for y in years] == path
    assert all(y.ebit_margin == A.ebit_margin for y in years)


def test_wrong_length_or_unknown_driver_is_refused():
    with pytest.raises(ValueError):
        engine_inputs(A, TODAY, {"growth": [D("0.1")]})
    with pytest.raises(ValueError):
        engine_inputs(A, TODAY, {"tax": [D("0.1")] * FORECAST_YEARS})
