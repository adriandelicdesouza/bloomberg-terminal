"""Period changes from batched closes. Pure arithmetic: no network."""

from __future__ import annotations

from decimal import Decimal

import pytest
from platform_data.adapters import price_history as ph


def _closes(*vals: str) -> list[Decimal]:
    return [Decimal(v) for v in vals]


def test_1d_compares_last_with_previous_close() -> None:
    assert ph.period_change(_closes("100", "110"), "1D") == Decimal("10.00")


def test_1w_uses_the_close_five_trading_days_back() -> None:
    closes = _closes("50", "100", "100", "100", "100", "100", "120")
    assert ph.period_change(closes, "1W") == Decimal("20.00")


def test_1m_uses_21_trading_days_back() -> None:
    closes = _closes(*(["100"] + ["100"] * 20 + ["150"]))
    assert ph.period_change(closes, "1M") == Decimal("50.00")


def test_short_history_is_none_not_zero() -> None:
    assert ph.period_change(_closes("100", "101"), "1W") is None


def test_unknown_period_raises() -> None:
    with pytest.raises(KeyError):
        ph.period_change(_closes("1", "2"), "1Y")


def test_fetch_with_no_symbols_makes_no_call() -> None:
    assert ph.fetch_closes_batch([]) == {}
