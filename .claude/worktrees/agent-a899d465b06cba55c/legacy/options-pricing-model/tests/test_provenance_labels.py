"""Provenance of the last-trade time and the option contract multiplier (issues #42 and #43)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest

from options_platform.data.market_data import (
    OptionRow,
    _row_from_cache,
    _row_to_cache,
    _rows_from_chain,
)
from options_platform.domain import (
    OptionContract,
    OptionType,
    Provenance,
    check_provenance,
)


def _chain(last_trade):
    return pd.DataFrame(
        [
            {
                "strike": 100.0,
                "bid": 2.0,
                "ask": 2.2,
                "lastPrice": 9.9,
                "impliedVolatility": 0.3,
                "volume": 10,
                "openInterest": 20,
                "contractSize": "REGULAR",
                "lastTradeDate": last_trade,
            }
        ]
    )


def test_last_trade_time_is_labelled_and_is_not_a_quote_time():
    when = pd.Timestamp("2026-11-12 15:59:00", tz="America/New_York")
    (row,) = _rows_from_chain(_chain(when), OptionType.CALL)
    assert row.last_trade_time == when.to_pydatetime()
    assert row.last_trade_time_provenance is Provenance.YFINANCE
    assert row.quote_timestamp is None
    assert row.quote_timestamp_provenance is Provenance.UNKNOWN
    # The mid still comes from the two-sided quote, never from the last trade.
    assert row.mid == pytest.approx(2.1)


def test_missing_last_trade_time_is_unknown():
    (row,) = _rows_from_chain(_chain(pd.NaT), OptionType.CALL)
    assert row.last_trade_time is None
    assert row.last_trade_time_provenance is Provenance.UNKNOWN


def test_last_trade_time_survives_the_cache_round_trip():
    when = datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
    row = OptionRow(
        strike=100.0,
        option_type=OptionType.PUT,
        bid=1.0,
        ask=1.1,
        last=1.05,
        market_iv=0.4,
        last_trade_time=when,
        last_trade_time_provenance=Provenance.YFINANCE,
    )
    back = _row_from_cache(_row_to_cache(row))
    assert back.last_trade_time == when
    assert back.last_trade_time_provenance is Provenance.YFINANCE


def test_value_without_provenance_is_rejected():
    with pytest.raises(ValueError):
        OptionRow(
            strike=100.0,
            option_type=OptionType.CALL,
            bid=1.0,
            ask=1.1,
            last=None,
            market_iv=None,
            last_trade_time=datetime(2026, 1, 2, tzinfo=UTC),
        )


def test_contract_multiplier_default_is_labelled_as_a_convention():
    contract = OptionContract(
        underlying="NFLX",
        expiration=date.today() + timedelta(days=30),
        strike=Decimal("100"),
        option_type=OptionType.CALL,
    )
    assert contract.contract_multiplier == 100
    assert contract.contract_multiplier_provenance is Provenance.CONVENTION


def test_unlabelled_contract_multiplier_is_rejected():
    with pytest.raises(ValueError):
        OptionContract(
            underlying="NFLX",
            expiration=date.today() + timedelta(days=30),
            strike=Decimal("100"),
            option_type=OptionType.CALL,
            contract_multiplier_provenance=Provenance.UNKNOWN,
        )


def test_check_provenance_accepts_convention_with_value():
    check_provenance("x", 100, Provenance.CONVENTION)
