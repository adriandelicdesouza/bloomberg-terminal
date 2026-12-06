import math

import pytest

from dcf_core.sensitivity import format_grid, sensitivity_grid
from dcf_core.valuation import calculate_dcf, present_value_of_ufcf
from dcf_core.wacc import after_tax_cost_of_debt, cost_of_equity, wacc, wacc_build_up


def test_capm_cost_of_equity():
    assert cost_of_equity(0.04, 1.2, 0.05) == pytest.approx(0.10)


def test_after_tax_cost_of_debt():
    assert after_tax_cost_of_debt(0.06, 0.25) == pytest.approx(0.045)


def test_wacc_market_value_weights():
    # 60/40 equity/debt, re 10%, rd 6% pre-tax at 25% tax -> 0.6*0.10 + 0.4*0.045 = 0.078
    assert wacc(600, 400, 0.10, 0.06, 0.25) == pytest.approx(0.078)


def test_wacc_all_equity_is_cost_of_equity():
    assert wacc(1000, 0, 0.09, 0.05, 0.21) == pytest.approx(0.09)


@pytest.mark.parametrize("e,d", [(0, 0), (-1, 10), (10, -1)])
def test_wacc_rejects_bad_weights(e, d):
    with pytest.raises(ValueError):
        wacc(e, d, 0.1, 0.05, 0.2)


def test_build_up_is_consistent():
    b = wacc_build_up(0.04, 1.2, 0.05, 0.06, 0.25, 600, 400)
    assert b["equity_weight"] + b["debt_weight"] == pytest.approx(1.0)
    assert b["wacc"] == pytest.approx(0.078)


def test_mid_year_raises_present_value_by_half_a_period():
    flows = [100.0, 110.0, 121.0]
    end = present_value_of_ufcf(flows, 0.1)
    mid = present_value_of_ufcf(flows, 0.1, mid_year=True)
    for e, m in zip(end, mid, strict=True):
        assert m == pytest.approx(e * math.sqrt(1.1))


def test_mid_year_leaves_terminal_value_discounting_unchanged():
    args = ([100.0, 110.0], 0.1, 0.02, 0.0, 0.0, 10.0)
    end = calculate_dcf(*args)
    mid = calculate_dcf(*args, mid_year=True)
    assert mid["present_value_of_terminal_value"] == pytest.approx(
        end["present_value_of_terminal_value"]
    )
    assert mid["implied_share_price"] > end["implied_share_price"]


def test_empty_forecast_is_refused():
    with pytest.raises(ValueError):
        calculate_dcf([], 0.1, 0.02, 0, 0, 1)


def test_sensitivity_grid_matches_single_valuations_and_marks_undefined_cells():
    flows = [100.0, 105.0, 110.0]
    waccs = [0.02, 0.08, 0.10]
    growths = [0.01, 0.03]
    grid = sensitivity_grid(flows, waccs, growths, debt=50, cash=10, shares_outstanding=20)
    assert grid[0][1] is None  # WACC 2% <= g 3%
    assert grid[1][0] == pytest.approx(
        calculate_dcf(flows, 0.08, 0.01, 50, 10, 20)["implied_share_price"]
    )
    # price falls as WACC rises and rises with terminal growth
    assert grid[1][0] > grid[2][0]
    assert grid[2][1] > grid[2][0]
    text = format_grid(grid, waccs, growths)
    assert "n/a" in text and "8.00%" in text
