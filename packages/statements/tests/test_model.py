from decimal import Decimal as D

import pytest

from statements import Drivers, IntegrityError, Opening, forecast, unlevered_fcff


def opening() -> Opening:
    return Opening(
        cash=D("100"),
        operating_current_assets=D("50"),
        ppe_net=D("200"),
        other_noncurrent_assets=D("30"),
        operating_current_liabilities=D("40"),
        debt=D("150"),
        other_liabilities=D("20"),
        equity=D("170"),  # assets 380 = claims 380
        revenue=D("1000"),
    )


def drivers(n: int = 2, growth: str = "0.10") -> list[Drivers]:
    return [
        Drivers(
            revenue_growth=D(growth),
            ebit_margin=D("0.20"),
            da_pct=D("0.05"),
            capex_pct=D("0.07"),
            operating_current_assets_pct=D("0.05"),
            operating_current_liabilities_pct=D("0.04"),
            tax_rate=D("0.25"),
            interest_rate=D("0.06"),
        )
        for _ in range(n)
    ]


def test_opening_balances():
    o = opening()
    assert o.total_assets() == o.total_claims() == D("380")


def test_balance_sheet_balances_every_year():
    f = forecast(opening(), drivers(5), first_year=2027)
    for y in f.years:
        assert all(c.ok for c in y.checks)
        b = y.balance
        assert b.cash + b.operating_current_assets + b.ppe_net + b.other_noncurrent_assets == (
            b.operating_current_liabilities + b.debt + b.other_liabilities + b.equity
        )


def test_first_year_by_hand():
    f = forecast(opening(), drivers(1), first_year=2027)
    y = f.years[0]
    # revenue 1100, EBIT 220, D&A 55, capex 77, interest 150*0.06=9
    assert y.revenue == D("1100")
    assert y.ebit == D("220")
    assert y.da == D("55")
    assert y.interest == D("9")
    # EBT 211, tax 52.75, NI 158.25
    assert y.tax == D("52.75")
    assert y.net_income == D("158.25")
    # OCA 55 (+5), OCL 44 (+4): change in NWC = 5 - 4 = 1
    # CFO = 158.25 + 55 - 5 + 4 = 212.25 ; CFI = -77 ; net change = 135.25
    assert y.cfo == D("212.25")
    assert y.cfi == D("-77")
    assert y.balance.cash == D("235.25")
    # PP&E = 200 + 77 - 55 = 222
    assert y.balance.ppe_net == D("222")
    # Equity = 170 + 158.25
    assert y.balance.equity == D("328.25")


def test_cash_ties_to_cash_flow():
    f = forecast(opening(), drivers(3), first_year=2027)
    prev_cash = opening().cash
    for y in f.years:
        assert y.balance.cash == prev_cash + y.net_change_in_cash
        prev_cash = y.balance.cash


def test_unlevered_fcff_matches_direct_formula():
    f = forecast(opening(), drivers(1), first_year=2027)
    y = f.years[0]
    # NOPAT = 220 * 0.75 = 165 ; +D&A 55 - capex 77 - dNWC 1 = 142
    assert unlevered_fcff(y) == D("142")


def test_integrity_error_on_broken_opening():
    bad = Opening(
        cash=D("100"),
        operating_current_assets=D("50"),
        ppe_net=D("200"),
        other_noncurrent_assets=D("30"),
        operating_current_liabilities=D("40"),
        debt=D("150"),
        other_liabilities=D("20"),
        equity=D("999"),
        revenue=D("1000"),
    )
    # Opening imbalance carries into the first year's balance check.
    with pytest.raises(IntegrityError):
        forecast(bad, drivers(1), first_year=2027)


def test_empty_drivers_rejected():
    with pytest.raises(ValueError):
        forecast(opening(), [], first_year=2027)
