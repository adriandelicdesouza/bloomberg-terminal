"""Golden values for the DCF arithmetic and its model wiring (assessment #7).

The hand example is the one in tests/test_nd_dcf_golden.py; these tests add the projected cash
flows,
the terminal-value share, and the equivalence of the per-year and WACC-build model forms.
"""

import pytest
from nd_fixtures import company_stub

from nd_geometry.dcf import company_model, project, wacc_of
from nd_geometry.valuator import EngineValuator

HAND = {
    "ebit_margin": 0.20,
    "tax_rate": 0.25,
    "capex_pct": 0.05,
    "da_pct": 0.04,
    "nwc_pct": 0.10,
    "other_reinvest_pct": 0.0,
    "wacc": 0.10,
    "terminal_growth": 0.02,
}
REVENUES = [100.0, 110.0, 121.0]


def test_projected_free_cash_flows_match_the_hand_computation():
    path = project(HAND, REVENUES)
    # Year 1: NOPAT 16.5 + D&A 4.4 - capex 5.5 - NWC 1.0 = 14.4. Year 2: 18.15 + 4.84 - 6.05 - 1.1
    # = 15.84.
    assert path["fcf"] == pytest.approx([14.4, 15.84], rel=1e-12)
    assert path["ebit"] == pytest.approx([22.0, 24.2], rel=1e-12)
    assert path["ebitda"] == pytest.approx([26.4, 29.04], rel=1e-12)


def test_terminal_value_share_matches_the_hand_computation():
    out = EngineValuator(shares=10.0, net_debt=20.0, mid_year=True).value(HAND, REVENUES)
    terminal = 15.84 * 1.02 / (0.10 - 0.02)
    pv_tv = terminal / 1.1**1.5
    pv_fcf = 14.4 / 1.1**0.5 + 15.84 / 1.1**1.5
    assert out["tv_share"] == pytest.approx(pv_tv / (pv_fcf + pv_tv), rel=1e-12)
    assert out["exit_multiple"] == pytest.approx(terminal / 29.04, rel=1e-12)


def test_built_wacc_equals_the_direct_wacc_it_implies():
    parts = {
        "rf": 0.04,
        "equity_beta": 1.0,
        "erp": 0.05,
        "cost_of_debt": 0.05,
        "debt_weight": 0.15,
        "tax_rate": 0.25,
    }
    # Ke = 0.04 + 1.0 * 0.05 = 0.09; WACC = 0.85 * 0.09 + 0.15 * 0.05 * 0.75 = 0.082125.
    assert wacc_of(parts) == pytest.approx(0.082125, rel=1e-12)
    assert wacc_of(dict(parts, wacc=0.10)) == 0.10  # a direct WACC takes precedence


def test_per_year_inputs_equal_to_the_scalar_inputs_give_the_same_price():
    company = company_stub()
    scalar_model, _ = company_model(company, years=3)
    yearly_model, _ = company_model(company, years=3, per_year=True)
    base = scalar_model.base_case()
    per_year = {}
    for name, value in base.items():
        if name in (
            "ebit_margin",
            "tax_rate",
            "capex_pct",
            "da_pct",
            "nwc_pct",
            "other_reinvest_pct",
        ):
            for t in (1, 2, 3):
                per_year[f"{name}_y{t}"] = value
        else:
            per_year[name] = value
    assert scalar_model.evaluate(base)["implied_price"] == pytest.approx(
        yearly_model.evaluate(per_year)["implied_price"], rel=1e-12
    )


def test_wacc_build_base_case_matches_the_direct_wacc_form():
    company = company_stub()
    direct, _ = company_model(company, years=3)
    built, _ = company_model(company, years=3, wacc_build=True)
    base = direct.base_case()
    parts = {"rf": 0.04, "equity_beta": 1.0, "erp": 0.05, "cost_of_debt": 0.05, "debt_weight": 0.15}
    built_base = {k: v for k, v in base.items() if k != "wacc"} | parts
    # The base tax rate in the stub is 0.25, so the built WACC is the hand value 0.082125 from
    # above.
    assert base["tax_rate"] == 0.25
    assert wacc_of(built_base) == pytest.approx(0.082125, rel=1e-12)
    direct_same = dict(base, wacc=0.082125)
    assert direct.evaluate(direct_same)["implied_price"] == pytest.approx(
        built.evaluate(built_base)["implied_price"], rel=1e-12
    )
