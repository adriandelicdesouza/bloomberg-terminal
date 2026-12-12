"""ETF fund parsing (#606): fields Yahoo returns are kept, the rest stay None."""

import datetime as dt
from decimal import Decimal

from platform_data.adapters.yahoo_quote import parse_fund, premium_discount

NOW = dt.datetime(2026, 12, 12, tzinfo=dt.UTC)


def test_etf_fields_and_premium_computed_in_decimal():
    info = {
        "quoteType": "ETF",
        "annualReportExpenseRatio": 0.0003,
        "totalAssets": 500000000000,
        "navPrice": 500.00,
        "regularMarketPrice": 500.50,
        "yield": 0.013,
        "category": "Large Blend",
        "fundFamily": "Vanguard",
    }
    f = parse_fund("VOO", info, [("AAPL", "Apple", 0.07)], {"technology": 0.3}, NOW)
    assert f is not None
    assert f.expense_ratio == Decimal("0.0003")
    assert f.premium_discount == Decimal("0.001")
    assert f.benchmark_index is None
    assert f.top_holdings == (("AAPL", "Apple", Decimal("0.07")),)
    assert f.sector_weights == (("technology", Decimal("0.3")),)


def test_net_expense_ratio_is_percent_and_missing_fields_stay_none():
    f = parse_fund("X", {"quoteType": "ETF", "netExpenseRatio": 0.2}, [], {}, NOW)
    assert f.expense_ratio == Decimal("0.002")
    assert f.nav is None and f.aum is None and f.premium_discount is None


def test_not_an_etf_returns_none():
    assert parse_fund("AAPL", {"quoteType": "EQUITY"}, [], {}, NOW) is None


def test_premium_needs_both_inputs():
    assert premium_discount(None, Decimal(1)) is None
    assert premium_discount(Decimal(1), Decimal(0)) is None
