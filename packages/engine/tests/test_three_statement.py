"""Three-statement roll (spec 13): balance, cash tie-out, and FCFF with leases and SBC."""

from decimal import Decimal as D

import pytest

from erp_engine.three_statement import (
    Opening,
    StatementIntegrityError,
    YearFlows,
    roll,
)


def flows(
    revenue, ebit, da, capex, oca, ocl=D(0), tax=D("0.25"), sbc=D(0), add_back=False
) -> YearFlows:
    return YearFlows(
        revenue=D(revenue),
        ebit=D(ebit),
        da=D(da),
        capex=D(capex),
        operating_current_assets=D(oca),
        operating_current_liabilities=D(ocl),
        tax_rate=D(tax),
        sbc=D(sbc),
        sbc_add_back=add_back,
    )


def test_one_year_by_hand():
    st = roll(Opening.from_nwc(D("100")), [flows("1100", "220", "55", "77", "110")])[0]
    # tax 55 on EBIT 220 at 25%; NI 165; dNWC = 110 - 100 = 10
    assert st.tax == D("55")
    assert st.net_income == D("165")
    assert st.delta_nwc == D("10")
    # CFO = 165 + 55 - 10 = 210 ; CFI = -77 ; cash = 133
    assert st.cfo == D("210")
    assert st.cash == D("133")
    # FCFF = 165 + 55 - 77 - 10 = 133
    assert st.unlevered_fcff == D("133")


def test_every_year_balances_and_cash_ties():
    years = [
        flows("1100", "220", "55", "77", "110"),
        flows("1166", "280", "58", "80", "117"),
        flows("1201", "300", "60", "60", "120"),
    ]
    for st in roll(Opening.from_nwc(D("100")), years):
        assert all(c.ok for c in st.checks)


def test_leases_and_sbc_add_back_keep_balance():
    # Lease-adjusted EBIT and D&A (ROU depreciation removed), SBC added back as non-cash.
    years = [
        flows("1100", "210", "45", "77", "110", sbc="22", add_back=True),
        flows("1166", "260", "47", "80", "117", sbc="23", add_back=True),
    ]
    stmts = roll(Opening.from_nwc(D("100")), years)
    for st in stmts:
        assert all(c.ok for c in st.checks)
    # FCFF includes the SBC add-back: NOPAT + D&A - capex - dNWC + SBC
    assert stmts[0].unlevered_fcff == D("210") - D("52.5") + D("45") - D("77") - D("10") + D("22")


def test_negative_ebit_gets_no_tax_credit():
    st = roll(Opening.from_nwc(D("100")), [flows("900", "-50", "40", "30", "90")])[0]
    assert st.tax == D("0")
    assert st.net_income == D("-50")


def test_broken_opening_raises():
    bad = Opening(
        cash=D(0),
        operating_current_assets=D("100"),
        ppe_net=D(0),
        other_noncurrent_assets=D(0),
        operating_current_liabilities=D(0),
        debt=D(0),
        other_liabilities=D(0),
        equity=D("999"),
    )
    with pytest.raises(StatementIntegrityError):
        roll(bad, [flows("1100", "220", "55", "77", "110")])


def test_debt_interest_changes_cash_not_fcff():
    no_debt = roll(Opening.from_nwc(D("100")), [flows("1100", "220", "55", "77", "110")])[0]
    o = Opening.from_nwc(D("100"), debt_0=D("500"))
    years = [
        YearFlows(
            revenue=D("1100"),
            ebit=D("220"),
            da=D("55"),
            capex=D("77"),
            operating_current_assets=D("110"),
            operating_current_liabilities=D(0),
            tax_rate=D("0.25"),
            sbc=D(0),
            sbc_add_back=False,
            interest_rate=D("0.06"),
        )
    ]
    with_debt = roll(o, years)[0]
    assert with_debt.interest == D("30")
    assert all(c.ok for c in with_debt.checks)
    assert with_debt.unlevered_fcff == no_debt.unlevered_fcff  # FCFF is unlevered
    assert with_debt.cash < no_debt.cash  # interest reduces cash, after tax


def test_with_year_overrides_changes_only_named_years():
    from decimal import Decimal as Dec

    from erp_engine.inputs import Operating, YearDrivers, with_year_overrides

    base = Operating(
        revenue_0=Dec(1000),
        nwc_0=Dec(100),
        years=tuple(
            YearDrivers(
                growth=Dec("0.05"),
                ebit_margin=Dec("0.20"),
                tax_rate=Dec("0.25"),
                da_pct=Dec("0.04"),
                capex_pct=Dec("0.05"),
                nwc_pct=Dec("0.10"),
            )
            for _ in range(3)
        ),
    )
    out = with_year_overrides(base, {2: {"ebit_margin": "0.30"}})
    assert out.years[0] == base.years[0]
    assert out.years[1].ebit_margin == Dec("0.30")
    assert out.years[2] == base.years[2]
    assert base.years[1].ebit_margin == Dec("0.20")  # input not mutated


@pytest.mark.parametrize(
    "bad",
    [{4: {"growth": "0.1"}}, {1: {"nope": "0.1"}}],
)
def test_with_year_overrides_rejects_bad_keys(bad):
    from decimal import Decimal as Dec

    from erp_engine.inputs import Operating, YearDrivers, with_year_overrides

    base = Operating(
        revenue_0=Dec(1000),
        nwc_0=Dec(100),
        years=(
            YearDrivers(
                growth=Dec("0.05"),
                ebit_margin=Dec("0.20"),
                tax_rate=Dec("0.25"),
                da_pct=Dec("0.04"),
                capex_pct=Dec("0.05"),
                nwc_pct=Dec("0.10"),
            ),
        ),
    )
    with pytest.raises(ValueError):
        with_year_overrides(base, bad)
