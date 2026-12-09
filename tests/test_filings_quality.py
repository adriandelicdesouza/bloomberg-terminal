"""Regression tests for the filings fixes that were depressing (or inflating) DCF values
in the signals page."""

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from nd_geometry.filings import company_from_facts, make_range  # noqa: E402
from synthetic_facts import LAST_YEAR, _instant, make_raw  # noqa: E402


def _gaap(raw):
    return raw["facts"]["us-gaap"]


def test_baseline_has_no_quality_flags():
    co = company_from_facts(make_raw())
    assert co.quality == ()
    assert co.shares == pytest.approx(98.0)
    assert co.net_debt == pytest.approx(900 + 100 - 300 - 100)


def test_stale_cover_page_falls_back_to_market_shares():
    # Visa: only a 2010 cover-page count and no undimensioned diluted count in the
    # company facts.
    raw = make_raw()
    raw["facts"]["dei"]["EntityCommonStockSharesOutstanding"]["units"]["shares"] = [
        {"end": "2010-01-27", "val": 469e6, "form": "10-Q", "filed": "2010-01-28"}
    ]
    del _gaap(raw)["WeightedAverageNumberOfDilutedSharesOutstanding"]
    co = company_from_facts(raw, market_shares=1_866e6)
    assert co.shares == pytest.approx(1_866.0)
    assert "shares_from_market" in co.quality
    no_market = company_from_facts(raw)
    assert (
        no_market.shares != no_market.shares and "no_shares" in no_market.quality
    )  # NaN, flagged


def test_share_mismatch_with_market_is_flagged_not_replaced():
    co = company_from_facts(make_raw(), market_shares=200e6)
    assert co.shares == pytest.approx(98.0) and "shares_mismatch" in co.quality


def test_newer_cash_tag_is_used_over_an_abandoned_one():
    # 3M: CashAndCashEquivalentsAtCarryingValue stops in 2017, the restricted-cash total
    # continues.
    raw = make_raw()
    _gaap(raw)["CashAndCashEquivalentsAtCarryingValue"]["units"]["USD"] = [
        _instant(2017, 50e6)
    ]
    _gaap(raw)["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"] = {
        "units": {"USD": [_instant(LAST_YEAR, 300e6)]}
    }
    co = company_from_facts(raw)
    assert "2024-12-31" in co.notes[0] and "stale_balance_sheet" not in co.quality
    assert co.net_debt == pytest.approx(600.0)


def test_missing_debt_tags_use_market_debt_instead_of_zero():
    # Ford, GM: debt carried under company-specific tags.
    raw = make_raw()
    for tag in ("LongTermDebtNoncurrent", "ShortTermBorrowings"):
        del _gaap(raw)[tag]
    co = company_from_facts(raw, market_debt=5_000e6)
    assert (
        co.net_debt == pytest.approx(5_000 - 400) and "debt_from_market" in co.quality
    )
    assert "no_debt_found" in company_from_facts(copy.deepcopy(raw)).quality


def test_negative_cash_gap_is_kept():
    # Retailers with negative working capital convert more than NOPAT + D&A into cash;
    # that used to be clipped to 0.
    co = company_from_facts(make_raw(cfo_gap=-0.02))
    assert co.drivers["other_reinvest_pct"].base == pytest.approx(-0.02, abs=1e-9)


def test_stock_pay_is_not_counted_as_cash():
    raw = make_raw(cfo_gap=-0.03)
    rev = {r["end"]: r["val"] for r in _gaap(raw)["Revenues"]["units"]["USD"]}
    _gaap(raw)["ShareBasedCompensation"] = {
        "units": {
            "USD": [
                {**r, "val": rev[r["end"]] * 0.03}
                for r in _gaap(raw)["Revenues"]["units"]["USD"]
            ]
        }
    }
    co = company_from_facts(raw)
    assert co.drivers["other_reinvest_pct"].base == pytest.approx(0.0, abs=1e-9)


def test_large_gap_is_capped_and_flagged():
    co = company_from_facts(make_raw(cfo_gap=0.30))
    assert co.drivers["other_reinvest_pct"].base == pytest.approx(0.08)
    assert "large_cash_gap" in co.quality


def test_median_base_ignores_a_one_off_year():
    low, base, high = make_range([0.20, 0.21, -0.20, 0.20], center="median")
    assert base == pytest.approx(0.20) and low == pytest.approx(-0.20)
    assert make_range([0.20, 0.21, -0.20, 0.20])[1] == pytest.approx(
        (0.21 - 0.20 + 0.20) / 3
    )


def test_financial_industries():
    from engine_api import is_financial

    assert (
        is_financial("Banks - Diversified")
        and is_financial("Insurance - Life")
        and is_financial("Capital Markets")
    )
    assert (
        not is_financial("Credit Services")
        and not is_financial(None)
        and not is_financial("Discount Stores")
    )
