"""WACC versus terminal-growth feasibility is checked before sampling (issue #10)."""

import pytest

from nd_geometry.dcf import built_wacc_range, company_model
from nd_geometry.filings import CompanyInputs, DriverSpec


def _company(tg=(0.01, 0.02, 0.03), wacc=(0.08, 0.10, 0.12)) -> CompanyInputs:
    drivers = {
        "revenue_growth": DriverSpec("revenue_growth", 0.02, 0.06, 0.10, "default"),
        "growth_fade_to": DriverSpec("growth_fade_to", 0.0, 0.03, 0.06, "default"),
        "ebit_margin": DriverSpec("ebit_margin", 0.10, 0.20, 0.30, "default"),
        "tax_rate": DriverSpec("tax_rate", 0.20, 0.25, 0.30, "default"),
        "capex_pct": DriverSpec("capex_pct", 0.03, 0.05, 0.07, "default"),
        "da_pct": DriverSpec("da_pct", 0.03, 0.045, 0.06, "default"),
        "nwc_pct": DriverSpec("nwc_pct", 0.05, 0.10, 0.15, "default"),
        "other_reinvest_pct": DriverSpec("other_reinvest_pct", 0.0, 0.0, 0.03, "default"),
        "wacc": DriverSpec("wacc", *wacc, "default"),
        "terminal_growth": DriverSpec("terminal_growth", *tg, "default"),
    }
    return CompanyInputs(
        ticker="TEST", name="Test Co", cik=0, as_of=None, fiscal_year_end=None,
        base_revenue=1000.0, shares=100.0, net_debt=0.0, drivers=drivers,
    )


def test_built_wacc_range_matches_hand_computed_extremes():
    low, high = built_wacc_range(_company())
    # Lowest: debt weight 0.30, rf 0.03, beta 0.8, erp 0.04, kd 0.04, tax 0.30.
    expected_low = 0.7 * (0.03 + 0.8 * 0.04) + 0.3 * 0.04 * (1 - 0.30)
    # Highest: debt weight 0.05, rf 0.055, beta 1.3, erp 0.07, kd 0.07, tax 0.20.
    expected_high = 0.95 * (0.055 + 1.3 * 0.07) + 0.05 * 0.07 * (1 - 0.20)
    assert low == pytest.approx(expected_low)
    assert high == pytest.approx(expected_high)


def test_seven_percent_growth_override_fails_before_sampling_and_names_drivers():
    # Issue #10: terminal growth up to 7% with wacc_build can meet a built WACC near 5%.
    company = _company(tg=(0.01, 0.02, 0.07))
    with pytest.raises(ValueError) as exc:
        company_model(company, wacc_build=True)
    message = str(exc.value)
    assert "terminal_growth" in message
    assert "equity_beta" in message and "debt_weight" in message


def test_feasible_built_wacc_builds_model():
    model, _ = company_model(_company(), wacc_build=True)
    assert "rf" in model.input_names and "wacc" not in model.input_names


def test_top_down_wacc_guard_still_fires():
    with pytest.raises(ValueError, match="wacc"):
        company_model(_company(tg=(0.01, 0.09, 0.09)), wacc_build=False)
