"""Opening balance sheet from reported lines (spec 13, Patch 2)."""

from decimal import Decimal

from erp_engine.three_statement import Opening, YearFlows, roll

D = Decimal
ZERO = D(0)


def _flow(**kw) -> YearFlows:
    base = dict(
        revenue=D(1100),
        ebit=D(110),
        da=D(20),
        capex=D(30),
        operating_current_assets=D(165),
        operating_current_liabilities=ZERO,
        tax_rate=D("0.21"),
        sbc=ZERO,
        sbc_add_back=False,
        interest_rate=ZERO,
    )
    base.update(kw)
    return YearFlows(**base)


def test_all_lines_unset_equals_from_nwc() -> None:
    a = Opening.from_balance_sheet(nwc_0=D(150), debt_0=D(40))
    assert a == Opening.from_nwc(D(150), D(40))


def test_fully_reported_balance_sheet_needs_no_plug() -> None:
    # assets 20 + 150 + 300 + 10 = 480; claims 25 + 40 + 5 + 410 = 480
    o = Opening.from_balance_sheet(
        nwc_0=D(150),
        debt_0=D(40),
        cash_0=D(20),
        ppe_net_0=D(300),
        other_noncurrent_assets_0=D(10),
        operating_current_liabilities_0=D(25),
        other_liabilities_0=D(5),
        equity_0=D(410),
    )
    assert o.plug_line == "" and o.plug_amount == ZERO
    assert o.cash == D(20) and o.debt == D(40) and o.equity == D(410)


def test_claims_surplus_goes_to_noncurrent_assets_plug() -> None:
    o = Opening.from_balance_sheet(
        nwc_0=D(150),
        debt_0=D(40),
        cash_0=D(20),
        ppe_net_0=D(300),
        operating_current_liabilities_0=D(25),
        other_liabilities_0=D(5),
        equity_0=D(400),
    )
    # claims 25+40+5+400 = 470; assets 20+150+300 = 470 -> balanced, no plug
    assert o.plug_amount == ZERO
    o2 = Opening.from_balance_sheet(
        nwc_0=D(150), debt_0=D(40), cash_0=D(20), ppe_net_0=D(300), equity_0=D(500)
    )
    assert o2.plug_line == "other_noncurrent_assets"
    assert o2.plug_amount == D(70)
    assert o2.other_noncurrent_assets == D(70)
    assert o2.cash == D(20) and o2.debt == D(40)


def test_assets_surplus_goes_to_other_liabilities_plug() -> None:
    o = Opening.from_balance_sheet(nwc_0=D(150), debt_0=D(40), cash_0=D(50), equity_0=D(100))
    assert o.plug_line == "other_liabilities"
    assert o.plug_amount == D(60)  # assets 200 vs claims 140
    assert o.other_liabilities == D(60)
    assert o.cash == D(50) and o.debt == D(40)


def test_roll_with_interest_balances_and_fcff_is_unlevered() -> None:
    flows = [
        _flow(),
        _flow(revenue=D(1210), ebit=D(121), capex=D(33), operating_current_assets=D(181.5)),
    ]
    levered = Opening.from_balance_sheet(
        nwc_0=D(150), debt_0=D(400), cash_0=D(20), ppe_net_0=D(300), equity_0=D(0)
    )
    unlev = Opening.from_balance_sheet(
        nwc_0=D(150), debt_0=ZERO, cash_0=D(20), ppe_net_0=D(300), equity_0=D(0)
    )
    rate = [
        _flow(interest_rate=D("0.05")),
        _flow(
            interest_rate=D("0.05"),
            revenue=D(1210),
            ebit=D(121),
            capex=D(33),
            operating_current_assets=D(181.5),
        ),
    ]
    with_debt = roll(levered, rate)
    without = roll(unlev, flows)
    assert with_debt[0].interest == D(20)  # 400 * 5%
    assert with_debt[0].net_income < without[0].net_income
    assert with_debt[0].cash != without[0].cash
    for a, b in zip(with_debt, without, strict=True):
        assert a.unlevered_fcff == b.unlevered_fcff
    assert all(c.ok for st in with_debt for c in st.checks)
