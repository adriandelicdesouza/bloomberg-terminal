"""Tests for US equity trading hours, holiday calendar, and worker job gating."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from app.api.market_hours import (
    NY,
    is_us_extended_open,
    is_us_market_open,
    is_us_tp_sl_window,
    is_us_trading_day,
    next_trading_day,
    us_equity_session,
    us_market_holidays,
)
from app.api.option_expiry import next_business_day
from app.worker import options_expiry, quote_history, tp_sl_check


def test_us_market_holidays_2026():
    holidays = us_market_holidays(2026)
    assert dt.date(2026, 1, 1) in holidays  # New Year's Day (Thu)
    assert dt.date(2026, 1, 19) in holidays  # MLK Day
    assert dt.date(2026, 2, 16) in holidays  # Presidents' Day
    assert dt.date(2026, 4, 3) in holidays  # Good Friday
    assert dt.date(2026, 5, 25) in holidays  # Memorial Day
    assert dt.date(2026, 6, 19) in holidays  # Juneteenth
    assert dt.date(2026, 7, 3) in holidays  # Independence Day observed (Jul 4 is Sat)
    assert dt.date(2026, 9, 7) in holidays  # Labor Day
    assert dt.date(2026, 11, 26) in holidays  # Thanksgiving
    assert dt.date(2026, 12, 25) in holidays  # Christmas


def test_new_years_saturday_not_observed_on_dec_31():
    # Jan 1, 2022 was Saturday; NYSE was open on Friday Dec 31, 2021.
    assert is_us_trading_day(dt.date(2021, 12, 31))
    assert dt.date(2022, 1, 1) not in us_market_holidays(2022)
    # Jan 1, 2023 was Sunday; NYSE observed it on Monday Jan 2, 2023.
    assert not is_us_trading_day(dt.date(2023, 1, 2))


def test_next_trading_day_skips_weekends_and_holidays():
    # Thursday before Good Friday 2026-04-03 -> Monday 2026-04-06
    assert next_trading_day(dt.date(2026, 4, 2)) == dt.date(2026, 4, 6)
    assert next_business_day(dt.date(2026, 4, 2)) == dt.date(2026, 4, 6)
    # Friday before Memorial Day 2026-05-25 -> Tuesday 2026-05-26
    assert next_trading_day(dt.date(2026, 5, 22)) == dt.date(2026, 5, 26)
    assert next_business_day(dt.date(2026, 5, 22)) == dt.date(2026, 5, 26)


def test_regular_and_extended_hours_and_tp_sl_window():
    # Tuesday 2026-05-26 (regular trading day, EDT)
    assert not is_us_market_open(dt.datetime(2026, 5, 26, 9, 29, tzinfo=NY))
    assert is_us_market_open(dt.datetime(2026, 5, 26, 9, 30, tzinfo=NY))
    assert is_us_market_open(dt.datetime(2026, 5, 26, 15, 59, tzinfo=NY))
    assert not is_us_market_open(dt.datetime(2026, 5, 26, 16, 0, tzinfo=NY))
    assert is_us_market_open(
        dt.datetime(2026, 5, 26, 16, 0, tzinfo=NY), inclusive_close=True
    )

    # Extended + regular total hours (04:00..20:00 ET)
    assert not is_us_extended_open(dt.datetime(2026, 5, 26, 3, 59, tzinfo=NY))
    assert is_us_extended_open(dt.datetime(2026, 5, 26, 4, 0, tzinfo=NY))
    assert is_us_extended_open(dt.datetime(2026, 5, 26, 19, 59, tzinfo=NY))
    assert is_us_extended_open(
        dt.datetime(2026, 5, 26, 20, 0, tzinfo=NY), inclusive_close=True
    )
    assert not is_us_extended_open(
        dt.datetime(2026, 5, 26, 20, 15, tzinfo=NY), inclusive_close=True
    )

    assert us_equity_session(dt.datetime(2026, 5, 26, 3, 45, tzinfo=NY)) == "closed"
    assert us_equity_session(dt.datetime(2026, 5, 26, 4, 0, tzinfo=NY)) == "pre"
    assert us_equity_session(dt.datetime(2026, 5, 26, 9, 30, tzinfo=NY)) == "regular"
    assert us_equity_session(dt.datetime(2026, 5, 26, 16, 0, tzinfo=NY)) == "after"
    assert us_equity_session(dt.datetime(2026, 5, 26, 20, 0, tzinfo=NY)) == "closed"

    # TP/SL window covers 04:00..20:05 ET (pre-market, regular, and 20:03 post-close)
    assert not is_us_tp_sl_window(dt.datetime(2026, 5, 26, 3, 48, tzinfo=NY))
    assert is_us_tp_sl_window(dt.datetime(2026, 5, 26, 4, 3, tzinfo=NY))
    assert is_us_tp_sl_window(dt.datetime(2026, 5, 26, 9, 33, tzinfo=NY))
    assert is_us_tp_sl_window(dt.datetime(2026, 5, 26, 20, 3, tzinfo=NY))
    assert not is_us_tp_sl_window(dt.datetime(2026, 5, 26, 20, 18, tzinfo=NY))

    # Holiday (Memorial Day 2026-05-25) is closed even at noon ET
    assert not is_us_market_open(dt.datetime(2026, 5, 25, 12, 0, tzinfo=NY))
    assert not is_us_extended_open(dt.datetime(2026, 5, 25, 12, 0, tzinfo=NY))
    assert not is_us_tp_sl_window(dt.datetime(2026, 5, 25, 12, 3, tzinfo=NY))


def test_worker_jobs_skip_outside_trading_hours_without_db_or_fetch():
    called = False

    def fail_fetch(_sym: str):
        nonlocal called
        called = True
        raise AssertionError("fetch should not be called when market is closed")

    job = quote_history.make_job(fail_fetch)
    # 03:45 ET overnight -> skipped
    res = job({"slot": dt.datetime(2026, 5, 26, 3, 45, tzinfo=NY)})
    assert res == {"market_closed": 1}
    assert not called

    # 20:15 ET after close -> skipped
    res = job({"slot": dt.datetime(2026, 5, 26, 20, 15, tzinfo=NY)})
    assert res == {"market_closed": 1}
    assert not called

    # Holiday at 12:00 ET -> skipped
    res = job({"slot": dt.datetime(2026, 5, 25, 12, 0, tzinfo=NY)})
    assert res == {"market_closed": 1}
    assert not called

    # TP/SL check at 03:48 ET and 20:18 ET -> skipped before touching DB
    assert tp_sl_check._job({"slot": dt.datetime(2026, 5, 26, 3, 48, tzinfo=NY)}) == {
        "market_closed": 1
    }
    assert tp_sl_check._job({"slot": dt.datetime(2026, 5, 26, 20, 18, tzinfo=NY)}) == {
        "market_closed": 1
    }

    # Options expiry on Memorial Day -> skipped before touching DB
    toronto = ZoneInfo("America/Toronto")
    assert options_expiry._job(
        {"slot": dt.datetime(2026, 5, 25, 18, 40, tzinfo=toronto)}
    ) == {"market_closed": 1}
