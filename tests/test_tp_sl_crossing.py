"""TP/SL crossing rule (TRD, D52). Pure tests, always run."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.api.valuation.tp_sl import Quote, first_crossing, usd_value

T0 = dt.datetime(2026, 12, 7, 15, 0, tzinfo=dt.UTC)


def q(minutes: int, last: str) -> Quote:
    return Quote(T0 + dt.timedelta(minutes=minutes), Decimal(last), "yahoo:yfinance")


def test_equal_to_take_profit_is_a_hit():
    hit = first_crossing("long", Decimal("104"), Decimal("95"), [q(0, "104.00")])
    assert hit is not None
    assert hit.kind == "tp"
    assert hit.level == Decimal("104")


def test_equal_to_stop_loss_is_a_hit():
    hit = first_crossing("long", Decimal("104"), Decimal("95"), [q(0, "95.00")])
    assert hit is not None
    assert hit.kind == "sl"


def test_just_inside_the_levels_is_no_hit():
    quotes = [q(0, "103.99"), q(1, "95.01")]
    assert first_crossing("long", Decimal("104"), Decimal("95"), quotes) is None


def test_first_crossing_wins_in_time_order_even_if_given_out_of_order():
    quotes = [q(30, "94.00"), q(10, "104.50"), q(5, "98.00")]
    hit = first_crossing("long", Decimal("104"), Decimal("95"), quotes)
    assert hit is not None
    assert hit.kind == "tp"
    assert hit.quote.quoted_at == T0 + dt.timedelta(minutes=10)


def test_sl_is_taken_when_one_quote_crosses_both_levels():
    # Only possible when the levels are inverted; the conservative answer is the SL.
    hit = first_crossing("long", Decimal("90"), Decimal("95"), [q(0, "92")])
    assert hit is not None
    assert hit.kind == "sl"


def test_no_quotes_no_hit():
    assert first_crossing("long", Decimal("104"), Decimal("95"), []) is None


def test_short_take_profit_is_hit_at_or_below_the_level():
    # Short: the profit side is down, so TP hits at or below the level.
    hit = first_crossing("short", Decimal("90"), Decimal("110"), [q(0, "90.00")])
    assert hit is not None
    assert hit.kind == "tp"
    assert hit.level == Decimal("90")


def test_short_stop_loss_is_hit_at_or_above_the_level():
    hit = first_crossing("short", Decimal("90"), Decimal("110"), [q(0, "110.00")])
    assert hit is not None
    assert hit.kind == "sl"


def test_short_just_inside_the_levels_is_no_hit():
    quotes = [q(0, "90.01"), q(1, "109.99")]
    assert first_crossing("short", Decimal("90"), Decimal("110"), quotes) is None


def test_short_gap_past_the_level_is_a_hit():
    hit = first_crossing("short", Decimal("90"), Decimal("110"), [q(0, "250")])
    assert hit is not None
    assert hit.kind == "sl"


def test_unknown_direction_never_hits():
    assert first_crossing("flat", Decimal("90"), Decimal("110"), [q(0, "200")]) is None


def test_usd_value_is_exact_decimal_at_the_stored_rate():
    assert usd_value(Decimal("104.50"), Decimal("0.7312")) == Decimal("76.4104")
    assert usd_value(Decimal("104.50"), None) is None


def test_missing_level_never_hits():
    assert first_crossing("long", None, Decimal("95"), [q(0, "1000")]) is None
    assert first_crossing("long", Decimal("104"), None, [q(0, "1")]) is None
