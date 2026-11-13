"""Default DCF correlation priors are applied by explicit driver class (issue #6)."""

import pytest
from nd_fixtures import company_stub

from nd_geometry.correlation import DRIVER_CLASS, default_dcf_correlation, driver_class
from nd_geometry.dcf import WACC_PARTS, company_model

REVENUE_DRIVERS = ("revenue_growth", "growth_fade_to")


def _names(per_year: bool, wacc_build: bool):
    model, _ = company_model(company_stub(), years=5, wacc_build=wacc_build, per_year=per_year)
    return model.input_names


def _rho(corr, a, b):
    i, j = corr.names.index(a), corr.names.index(b)
    return float(corr.matrix[i, j])


def test_every_model_input_has_an_explicit_class():
    names = _names(per_year=True, wacc_build=True)
    for name in names:
        base = name.rsplit("_y", 1)[0] if "_y" in name else name
        assert base in DRIVER_CLASS or base in REVENUE_DRIVERS, f"{name} has no explicit class"


@pytest.mark.parametrize("year", [1, 3, 5])
def test_per_year_capex_margin_prior_reaches_its_year(year):
    corr = default_dcf_correlation(_names(per_year=True, wacc_build=True))
    assert _rho(corr, f"capex_pct_y{year}", f"da_pct_y{year}") == pytest.approx(0.60)
    assert _rho(corr, f"ebit_margin_y{year}", f"capex_pct_y{year}") == pytest.approx(-0.20)


def test_rate_prior_applies_to_risk_free_rate_when_wacc_is_built():
    corr = default_dcf_correlation(_names(per_year=True, wacc_build=True))
    assert _rho(corr, "rf", "terminal_growth") == pytest.approx(0.30)


def test_top_down_wacc_prior_still_applies():
    corr = default_dcf_correlation(_names(per_year=False, wacc_build=False))
    assert _rho(corr, "wacc", "terminal_growth") == pytest.approx(0.30)


@pytest.mark.parametrize("block", ["rf", "equity_beta", "erp", "cost_of_debt", "debt_weight"])
def test_wacc_blocks_are_uncorrelated_with_revenue_drivers(block):
    corr = default_dcf_correlation(_names(per_year=True, wacc_build=True))
    for driver in REVENUE_DRIVERS:
        if block == "rf":
            continue  # rf carries the documented rate prior, tested separately
        assert _rho(corr, block, driver) == 0.0


def test_demand_drivers_keep_their_build_prior():
    corr = default_dcf_correlation(_names(per_year=True, wacc_build=True))
    assert _rho(corr, "revenue_growth", "growth_fade_to") == pytest.approx(0.25)
    assert _rho(corr, "revenue_growth", "ebit_margin_y2") == pytest.approx(0.25)


def test_year_suffix_classification():
    assert driver_class("capex_pct_y3") == "margin"
    assert driver_class("rf") == "rate"
    assert driver_class("revenue_growth") == "demand"
    assert {p.name for p in WACC_PARTS} <= set(DRIVER_CLASS)


def test_combined_defaults_match_the_documented_priors():
    """The /api/combined defaults (WACC built, per-year inputs, 5 years) give exactly the documented
    pairs.

    The expected table is written out from docs/METHODOLOGY.md, not read from the module constants,
    so a
    change to DCF_PRIORS or the class rules fails here until the methodology is updated with it.
    """
    corr = default_dcf_correlation(_names(per_year=True, wacc_build=True))
    expected: dict[frozenset, float] = {}
    for t in range(1, 6):
        expected[frozenset({f"capex_pct_y{t}", f"da_pct_y{t}"})] = (
            0.60  # margin inputs within a year
        )
        expected[frozenset({f"ebit_margin_y{t}", f"capex_pct_y{t}"})] = -0.20
        expected[frozenset({f"ebit_margin_y{t}", f"other_reinvest_pct_y{t}"})] = -0.20
        expected[frozenset({"revenue_growth", f"ebit_margin_y{t}"})] = 0.25  # demand with margin
        expected[frozenset({"growth_fade_to", f"ebit_margin_y{t}"})] = 0.25
    expected[frozenset({"rf", "terminal_growth"})] = 0.30  # rate prior on the risk-free rate
    expected[frozenset({"revenue_growth", "growth_fade_to"})] = 0.25  # demand with demand

    actual: dict[frozenset, float] = {}
    names = corr.names
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            rho = _rho(corr, a, b)
            if rho != 0.0:
                actual[frozenset({a, b})] = rho

    assert set(actual) == set(expected), sorted(map(sorted, set(actual) ^ set(expected)))
    for pair, rho in expected.items():
        assert actual[pair] == pytest.approx(rho), sorted(pair)
    assert len(actual) == 27
    assert len({round(r, 6) for r in actual.values()}) > 1  # not a single flat prior
