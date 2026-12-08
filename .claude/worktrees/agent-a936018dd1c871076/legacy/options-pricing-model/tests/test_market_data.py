import json
import time
from datetime import UTC, date, datetime

import pandas as pd
import pytest

from options_platform.data.market_data import (
    OptionRow,
    Snapshot,
    YFinanceAdapter,
    _rows_from_chain,
    rate_from_irx_percent,
    realized_vol,
)
from options_platform.domain import OptionType, Provenance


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
    # Issue #4 example: bid 0.50, ask 0.99 is a 66% spread on the mid, above the 25% limit.
    row = OptionRow(100, OptionType.CALL, bid=0.50, ask=0.99, last=None, market_iv=None)
    assert row.mid is None


def test_spread_threshold_default_is_25_percent():
    from options_platform.data.quotes import MAX_RELATIVE_SPREAD

    assert MAX_RELATIVE_SPREAD == pytest.approx(0.25)


def test_spread_at_threshold_is_kept_and_above_it_is_dropped():
    # Mid 1.00. A 25% spread (0.875 to 1.125) is at the limit and kept; a 30% spread is excluded.
    at_limit = OptionRow(100, OptionType.CALL, bid=0.875, ask=1.125, last=None, market_iv=None)
    assert at_limit.mid == pytest.approx(1.0)
    wide = OptionRow(100, OptionType.CALL, bid=0.85, ask=1.15, last=2.0, market_iv=None)
    assert wide.mid is None
    assert wide.quote_issue == "spread wider than 25% of mid"
    assert wide.last_trade == pytest.approx(2.0)  # kept as a labelled field, never a mid


def test_checked_mid_accepts_a_caller_threshold():
    from options_platform.data.quotes import checked_mid

    # The same 30% quote is rejected by the default rule and accepted at a 50% threshold.
    assert checked_mid(0.85, 1.15, spot=100.0, strike=100.0, option_type=OptionType.CALL)[0] is None
    mid, reason = checked_mid(0.85, 1.15, 100.0, 100.0, OptionType.CALL, max_relative_spread=0.5)
    assert mid == pytest.approx(1.0) and reason is None


def test_risk_neutral_density_input_uses_the_same_rule():
    from nd_geometry.option_combine import chain_from_snapshot

    snap = Snapshot(
        ticker="TEST",
        fetched_at=time.time(),
        spot=100.0,
        risk_free_rate=0.04,
        realized_vol=0.2,
        expiry=None,
        rows=(
            OptionRow(100, OptionType.CALL, bid=1.0, ask=1.1, last=None, market_iv=None),  # kept
            OptionRow(
                105, OptionType.CALL, bid=0.85, ask=1.15, last=2.0, market_iv=None
            ),  # 30%: out
            OptionRow(
                110, OptionType.CALL, bid=0.0, ask=0.4, last=2.0, market_iv=None
            ),  # zero bid: out
            OptionRow(
                115, OptionType.CALL, bid=2.0, ask=1.5, last=None, market_iv=None
            ),  # crossed: out
        ),
    )
    quotes = chain_from_snapshot(snap)
    assert [strike for strike, _, _ in quotes] == [100.0]
    assert quotes[0][2] == pytest.approx(1.05)


def test_shared_rule_rejects_mid_below_intrinsic():
    from options_platform.data.quotes import checked_mid

    mid, reason = checked_mid(
        bid=9.0, ask=9.4, spot=100.0, strike=90.0, option_type=OptionType.CALL
    )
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


# --- options provenance: volume, open interest, quote timestamp, contract multiplier ---


def _chain(**columns):
    base = {
        "strike": [100.0],
        "bid": [1.0],
        "ask": [1.2],
        "lastPrice": [1.1],
        "impliedVolatility": [0.25],
        "volume": [250.0],
        "openInterest": [1200.0],
        "contractSize": ["REGULAR"],
    }
    base.update(columns)
    return pd.DataFrame(base)


def test_chain_rows_carry_source_volume_and_open_interest():
    (row,) = _rows_from_chain(_chain(), OptionType.CALL)
    assert row.volume == 250 and row.volume_provenance is Provenance.YFINANCE
    assert row.open_interest == 1200 and row.open_interest_provenance is Provenance.YFINANCE
    assert isinstance(row.volume, int) and isinstance(row.open_interest, int)


def test_existing_row_fields_are_unchanged_by_provenance_fields():
    (row,) = _rows_from_chain(_chain(), OptionType.CALL)
    assert (row.strike, row.bid, row.ask, row.last, row.market_iv) == (100.0, 1.0, 1.2, 1.1, 0.25)
    assert row.mid == pytest.approx(1.1)
    assert row.option_type is OptionType.CALL


def test_zero_volume_is_a_real_value_not_missing():
    (row,) = _rows_from_chain(_chain(volume=[0.0], openInterest=[0.0]), OptionType.PUT)
    assert row.volume == 0 and row.volume_provenance is Provenance.YFINANCE
    assert row.open_interest == 0 and row.open_interest_provenance is Provenance.YFINANCE


def test_nan_volume_and_open_interest_are_unknown_not_zero():
    nan = float("nan")
    (row,) = _rows_from_chain(_chain(volume=[nan], openInterest=[nan]), OptionType.CALL)
    assert row.volume is None and row.volume_provenance is Provenance.UNKNOWN
    assert row.open_interest is None and row.open_interest_provenance is Provenance.UNKNOWN


def test_absent_columns_are_unknown():
    df = pd.DataFrame({"strike": [100.0], "bid": [1.0], "ask": [1.2], "lastPrice": [1.1]})
    (row,) = _rows_from_chain(df, OptionType.CALL)
    assert row.volume is None and row.volume_provenance is Provenance.UNKNOWN
    assert row.open_interest is None and row.open_interest_provenance is Provenance.UNKNOWN
    assert row.contract_multiplier is None
    assert row.contract_multiplier_provenance is Provenance.UNKNOWN


def test_fractional_or_negative_counts_are_unknown():
    (row,) = _rows_from_chain(_chain(volume=[2.5], openInterest=[-3.0]), OptionType.CALL)
    assert row.volume is None and row.volume_provenance is Provenance.UNKNOWN
    assert row.open_interest is None and row.open_interest_provenance is Provenance.UNKNOWN


def test_label_contract_size_leaves_multiplier_unknown_and_is_not_defaulted():
    # yfinance reports contractSize as the label "REGULAR". That is not a number, so the
    # multiplier is unknown. It must not be filled in with the usual 100.
    (row,) = _rows_from_chain(_chain(contractSize=["REGULAR"]), OptionType.CALL)
    assert row.contract_multiplier is None
    assert row.contract_multiplier_provenance is Provenance.UNKNOWN


def test_numeric_contract_size_is_taken_from_source():
    (row,) = _rows_from_chain(_chain(contractSize=[100.0]), OptionType.CALL)
    assert row.contract_multiplier == 100
    assert row.contract_multiplier_provenance is Provenance.YFINANCE


def test_non_positive_contract_size_is_unknown():
    (row,) = _rows_from_chain(_chain(contractSize=[0.0]), OptionType.CALL)
    assert row.contract_multiplier is None
    assert row.contract_multiplier_provenance is Provenance.UNKNOWN


def test_quote_timestamp_is_unknown_because_yfinance_gives_only_trade_time():
    # lastTradeDate is when the option last traded. It is not the time of a quote, so the adapter
    # records no quote timestamp.
    df = _chain()
    df["lastTradeDate"] = [pd.Timestamp("2026-11-12 15:59:00", tz="UTC")]
    (row,) = _rows_from_chain(df, OptionType.CALL)
    assert row.quote_timestamp is None
    assert row.quote_timestamp_provenance is Provenance.UNKNOWN


def test_optionrow_rejects_value_without_provenance_and_provenance_without_value():
    with pytest.raises(ValueError, match="provenance is unknown"):
        OptionRow(100, OptionType.CALL, 1.0, 1.1, None, None, volume=5)
    with pytest.raises(ValueError, match="is missing"):
        OptionRow(
            100,
            OptionType.CALL,
            1.0,
            1.1,
            None,
            None,
            open_interest=None,
            open_interest_provenance=Provenance.YFINANCE,
        )


def test_provenance_fields_round_trip_through_cache(tmp_path):
    adapter = YFinanceAdapter(cache_dir=tmp_path, ttl_seconds=60)
    ts = datetime(2026, 11, 12, 15, 59, tzinfo=UTC)
    row = OptionRow(
        100,
        OptionType.CALL,
        bid=1.0,
        ask=1.2,
        last=1.1,
        market_iv=0.25,
        volume=250,
        volume_provenance=Provenance.YFINANCE,
        open_interest=None,
        quote_timestamp=ts,
        quote_timestamp_provenance=Provenance.YFINANCE,
        contract_multiplier=None,
        contract_multiplier_provenance=Provenance.UNKNOWN,
    )
    snap = Snapshot("AAPL", time.time(), 190.0, 0.04, 0.2, date(2027, 1, 15), rows=(row,))
    adapter._write_cache("AAPL_prov", snap)
    back = adapter._read_cache("AAPL_prov")
    assert back is not None
    assert back.rows[0] == row


def test_cache_written_before_provenance_fields_reads_back_as_unknown(tmp_path):
    # A cache file from before these fields existed has no such keys.
    old = {
        "ticker": "AAPL",
        "fetched_at": time.time(),
        "spot": 190.0,
        "risk_free_rate": 0.04,
        "realized_vol": 0.2,
        "expiry": "2027-01-15",
        "rows": [
            {
                "strike": 190.0,
                "option_type": "call",
                "bid": 5.0,
                "ask": 5.2,
                "last": 5.1,
                "market_iv": 0.25,
            }
        ],
        "notes": [],
        "dividend_yield": None,
        "dividend_source": None,
    }
    (tmp_path / "AAPL_old.json").write_text(json.dumps(old))
    back = YFinanceAdapter(cache_dir=tmp_path, ttl_seconds=60)._read_cache("AAPL_old")
    assert back is not None
    (row,) = back.rows
    assert row.bid == 5.0 and row.mid == pytest.approx(5.1)
    assert row.volume is None and row.volume_provenance is Provenance.UNKNOWN
    assert row.open_interest is None and row.open_interest_provenance is Provenance.UNKNOWN
    assert row.quote_timestamp is None and row.quote_timestamp_provenance is Provenance.UNKNOWN
    assert row.contract_multiplier is None
    assert row.contract_multiplier_provenance is Provenance.UNKNOWN
