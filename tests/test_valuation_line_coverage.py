"""Valuation reads the common ways filers report revenue and operating income.

Banks, REITs and some industrials report under other line names. A security with
facts but none of the lines the valuation reads must say which lines it looked for,
not "0 stored".
"""

import datetime as dt

import pytest

from app.api.valuation import history
from app.api.valuation.assumptions import Market, Unavailable, derive

TODAY = dt.date(2026, 12, 11)


@pytest.mark.parametrize(
    "tag",
    [
        "RevenuesNetOfInterestExpense",
        "InterestAndDividendIncomeOperating",
        "RealEstateRevenueNet",
    ],
)
def test_revenue_lines_cover_banks_and_reits(tag):
    assert tag in history.FLOW_TAGS["revenue"]


def test_pretax_and_operating_lines_cover_alternative_names():
    assert (
        "IncomeLossBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"
        in history.FLOW_TAGS["pretax"]
    )
    assert "OperatingIncomeLossFromContinuingOperations" in history.FLOW_TAGS["ebit"]


def test_no_years_says_what_was_looked_for():
    market = Market(
        rf=None,
        rf_date=None,
        erp=None,
        erp_date=None,
        beta_raw=None,
        price=None,
        price_date=None,
    )
    with pytest.raises(Unavailable) as err:
        derive([], None, market, TODAY)
    message = str(err.value)
    assert "no revenue and operating income" in message
    assert "0 stored" not in message


@pytest.mark.parametrize(
    "tag",
    ["CashCashEquivalentsAndShortTermInvestments", "Cash"],
)
def test_cash_lines_cover_alternative_names(tag):
    assert tag in history.INSTANT_TAGS["cash"]
