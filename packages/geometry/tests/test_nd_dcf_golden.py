"""Golden test: the DCF arithmetic matches a hand-computed mid-year example (issue #7)."""

import pytest

from nd_geometry.valuator import EngineValuator


def dcf_value(v, revenues, *, shares, net_debt, mid_year=True):
    """The erp_engine valuation of one draw (the Valuator the model uses)."""
    valuator = EngineValuator(shares=shares, net_debt=net_debt, mid_year=mid_year)
    return valuator.value(v, revenues)


# Hand computation, two forecast years, mid-year discounting, WACC 10%, terminal growth 2%.
#   revenue: 100 (base), 110, 121
#   year 1: EBIT 22.0, tax 5.5 -> NOPAT 16.5; + D&A 4.4 - capex 5.5 - NWC 0.1 * 10 = 1.0 -> FCF 14.4
#   year 2: EBIT 24.2, tax 6.05 -> NOPAT 18.15; + D&A 4.84 - capex 6.05 - NWC 0.1 * 11 = 1.1
#   -> FCF 15.84
#   terminal value at the end of year 2: 15.84 * 1.02 / (0.10 - 0.02)
#   PV of FCF with mid-year timing: 14.4 / 1.1^0.5 + 15.84 / 1.1^1.5
#   PV of terminal value discounted with the final-year timing: TV / 1.1^1.5
#   price = (EV - net debt) / shares, with net debt 20 and 10 shares.
INPUTS = {
    "ebit_margin": 0.20,
    "tax_rate": 0.25,
    "capex_pct": 0.05,
    "da_pct": 0.04,
    "nwc_pct": 0.10,
    "other_reinvest_pct": 0.0,
    "wacc": 0.10,
    "terminal_growth": 0.02,
}


def test_dcf_matches_hand_computed_mid_year_example():
    out = dcf_value(INPUTS, [100.0, 110.0, 121.0], shares=10.0, net_debt=20.0, mid_year=True)
    fcf1, fcf2 = 14.4, 15.84
    terminal = fcf2 * 1.02 / (0.10 - 0.02)
    pv_fcf = fcf1 / 1.1**0.5 + fcf2 / 1.1**1.5
    pv_tv = terminal / 1.1**1.5
    ev = pv_fcf + pv_tv
    assert out["enterprise_value"] == pytest.approx(ev, rel=1e-12)
    assert out["implied_price"] == pytest.approx((ev - 20.0) / 10.0, rel=1e-12)


def test_dcf_end_of_year_timing_when_mid_year_is_off():
    out = dcf_value(INPUTS, [100.0, 110.0, 121.0], shares=10.0, net_debt=20.0, mid_year=False)
    terminal = 15.84 * 1.02 / (0.10 - 0.02)
    ev = 14.4 / 1.1 + 15.84 / 1.1**2 + terminal / 1.1**2
    assert out["enterprise_value"] == pytest.approx(ev, rel=1e-12)


def test_wacc_at_or_below_growth_is_refused():
    bad = dict(INPUTS, wacc=0.02, terminal_growth=0.02)
    with pytest.raises(ValueError, match="WACC must be greater than terminal growth"):
        dcf_value(bad, [100.0, 110.0, 121.0], shares=10.0, net_debt=20.0)
