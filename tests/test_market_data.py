import time
from datetime import date

import pytest

from options_platform.data.market_data import (
    OptionRow,
    Snapshot,
    YFinanceAdapter,
    rate_from_irx_percent,
    realized_vol,
)
from options_platform.domain import OptionType


def test_realized_vol_flat_series_is_zero():
    assert realized_vol([100.0] * 10) == pytest.approx(0.0)


def test_realized_vol_needs_two_returns():
    assert realized_vol([100.0, 101.0]) is None


def test_realized_vol_known_alternating_series():
    closes = [100, 110, 100, 110, 100, 110]
    v = realized_vol(closes)
    assert v is not None and v > 0


def test_rate_conversion():
    assert rate_from_irx_percent(4.5) == pytest.approx(0.045)
    assert rate_from_irx_percent(None) is None
    assert rate_from_irx_percent(0) is None


def test_mid_prefers_bid_ask():
    row = OptionRow(100, OptionType.CALL, bid=1.0, ask=1.2, last=0.9, market_iv=0.2)
    assert row.mid == pytest.approx(1.1)
    # Issue #4: a last trade is never used as a mid. It is kept only as a labelled field.
    row2 = OptionRow(100, OptionType.CALL, bid=None, ask=None, last=0.9, market_iv=None)
    assert row2.mid is None
    assert row2.last_trade == pytest.approx(0.9)
    assert row2.quote_issue == "missing bid or ask"


def test_stale_last_trade_is_not_a_mid_for_zero_bid():
    # Issue #4 example: bid 0, ask 0.05, last 2.40 -> no mid.
    row = OptionRow(100, OptionType.CALL, bid=0.0, ask=0.05, last=2.40, market_iv=None)
    assert row.mid is None
    assert row.quote_issue == "zero bid or ask"


def test_crossed_market_has_no_mid():
    # Issue #4 example: bid 3.0, ask 2.0.
    row = OptionRow(100, OptionType.CALL, bid=3.0, ask=2.0, last=None, market_iv=None)
    assert row.mid is None
    assert row.quote_issue.startswith("crossed")


def test_wide_quote_has_no_mid():
    # Issue #4 example: bid 0.50, ask 0.99 is a 66% spread on the mid, above the 50% limit.
    row = OptionRow(100, OptionType.CALL, bid=0.50, ask=0.99, last=None, market_iv=None)
    assert row.mid is None


def test_shared_rule_rejects_mid_below_intrinsic():
    from options_platform.data.quotes import checked_mid

    mid, reason = checked_mid(bid=9.0, ask=9.4, spot=100.0, strike=90.0, option_type=OptionType.CALL)
    assert mid is None and reason == "mid below intrinsic value"


def test_cache_round_trip(tmp_path):
    adapter = YFinanceAdapter(cache_dir=tmp_path, ttl_seconds=60)
    snap = Snapshot(
        ticker="AAPL",
        fetched_at=time.time(),
        spot=190.5,
        risk_free_rate=0.045,
        realized_vol=0.22,
        expiry=date(2027, 1, 15),
        rows=(OptionRow(190, OptionType.CALL, 5.0, 5.2, 5.1, 0.25),),
        notes=("ok",),
    )
    adapter._write_cache("AAPL_test", snap)
    back = adapter._read_cache("AAPL_test")
    assert back is not None
    assert back.spot == 190.5
    assert back.expiry == date(2027, 1, 15)
    assert back.rows[0].option_type is OptionType.CALL
    assert back.notes == ("ok",)


def test_cache_expires(tmp_path):
    adapter = YFinanceAdapter(cache_dir=tmp_path, ttl_seconds=1)
    snap = Snapshot("MSFT", time.time() - 100, 400.0, 0.04, 0.2, None)
    adapter._write_cache("MSFT_old", snap)
    assert adapter._read_cache("MSFT_old") is None