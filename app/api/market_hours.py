"""US equity regular trading hours and NYSE/NASDAQ holiday calendar (stdlib-only).

Regular session is 09:30–16:00 America/New_York on non-holiday weekdays.
"""

from __future__ import annotations

import datetime as dt
from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
EXTENDED_OPEN = dt.time(4, 0)
MARKET_OPEN = dt.time(9, 30)
MARKET_CLOSE = dt.time(16, 0)
EXTENDED_CLOSE = dt.time(20, 0)
TP_SL_CLOSE_GRACE = dt.time(20, 5)


def _easter_sunday(year: int) -> dt.date:
    """Gregorian Easter Sunday (Anonymous algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> dt.date:
    """Return the n-th ``weekday`` (0=Mon..6=Sun) in ``year``/``month``."""
    first = dt.date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + dt.timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> dt.date:
    """Last occurrence of ``weekday`` (0=Mon..6=Sun) in ``year``/``month``."""
    if month == 12:
        last = dt.date(year, 12, 31)
    else:
        last = dt.date(year, month + 1, 1) - dt.timedelta(days=1)
    offset = (last.weekday() - weekday) % 7
    return last - dt.timedelta(days=offset)


def _observed(day: dt.date, *, observe_saturday: bool = True) -> dt.date | None:
    """Shift weekend holidays to Friday (if Sat) or Monday (if Sun)."""
    if day.weekday() == 5:  # Saturday
        return day - dt.timedelta(days=1) if observe_saturday else None
    if day.weekday() == 6:  # Sunday
        return day + dt.timedelta(days=1)
    return day


@lru_cache(maxsize=32)
def us_market_holidays(year: int) -> frozenset[dt.date]:
    """Standard NYSE/NASDAQ full-day market holidays for ``year``."""
    holidays: set[dt.date] = set()

    # New Year's Day: NYSE does not observe Saturday Jan 1 on prior Dec 31.
    nyd = _observed(dt.date(year, 1, 1), observe_saturday=False)
    if nyd is not None:
        holidays.add(nyd)

    holidays.add(_nth_weekday(year, 1, 0, 3))  # MLK Jr. Day (3rd Mon Jan)
    holidays.add(_nth_weekday(year, 2, 0, 3))  # Presidents' Day (3rd Mon Feb)
    holidays.add(_easter_sunday(year) - dt.timedelta(days=2))  # Good Friday
    holidays.add(_last_weekday(year, 5, 0))  # Memorial Day (last Mon May)

    if year >= 2022:
        juneteenth = _observed(dt.date(year, 6, 19))
        if juneteenth is not None:
            holidays.add(juneteenth)

    july4 = _observed(dt.date(year, 7, 4))
    if july4 is not None:
        holidays.add(july4)

    holidays.add(_nth_weekday(year, 9, 0, 1))  # Labor Day (1st Mon Sep)
    holidays.add(_nth_weekday(year, 11, 3, 4))  # Thanksgiving (4th Thu Nov)

    xmas = _observed(dt.date(year, 12, 25))
    if xmas is not None:
        holidays.add(xmas)

    return frozenset(holidays)


def is_us_trading_day(day: dt.date) -> bool:
    """True when ``day`` is a weekday and not a US equity market holiday."""
    return day.weekday() < 5 and day not in us_market_holidays(day.year)


def next_trading_day(day: dt.date) -> dt.date:
    """The next US equity trading day strictly after ``day``."""
    nxt = day + dt.timedelta(days=1)
    while not is_us_trading_day(nxt):
        nxt += dt.timedelta(days=1)
    return nxt


def _to_ny(now: dt.datetime | None) -> dt.datetime:
    if now is None:
        return dt.datetime.now(dt.UTC).astimezone(NY)
    if now.tzinfo is None:
        return now.replace(tzinfo=NY)
    return now.astimezone(NY)


def is_us_market_open(
    now: dt.datetime | None = None,
    *,
    inclusive_close: bool = False,
) -> bool:
    """True during regular US equity hours (09:30–16:00 ET) on a trading day."""
    local = _to_ny(now)
    if not is_us_trading_day(local.date()):
        return False
    t = local.time()
    if inclusive_close:
        return MARKET_OPEN <= t <= MARKET_CLOSE
    return MARKET_OPEN <= t < MARKET_CLOSE


def is_us_extended_open(
    now: dt.datetime | None = None,
    *,
    inclusive_close: bool = False,
) -> bool:
    """True during US equity extended + regular hours (04:00–20:00 ET)."""
    local = _to_ny(now)
    if not is_us_trading_day(local.date()):
        return False
    t = local.time()
    if inclusive_close:
        return EXTENDED_OPEN <= t <= EXTENDED_CLOSE
    return EXTENDED_OPEN <= t < EXTENDED_CLOSE


def us_equity_session(
    now: dt.datetime | None = None,
) -> Literal["pre", "regular", "after", "closed"]:
    """Current US equity session phase in America/New_York."""
    local = _to_ny(now)
    if not is_us_trading_day(local.date()):
        return "closed"
    t = local.time()
    if EXTENDED_OPEN <= t < MARKET_OPEN:
        return "pre"
    if MARKET_OPEN <= t < MARKET_CLOSE:
        return "regular"
    if MARKET_CLOSE <= t < EXTENDED_CLOSE:
        return "after"
    return "closed"


def is_us_tp_sl_window(now: dt.datetime | None = None) -> bool:
    """True during 04:00–20:05 ET on a trading day (covers 20:03 post-close check)."""
    local = _to_ny(now)
    if not is_us_trading_day(local.date()):
        return False
    return EXTENDED_OPEN <= local.time() <= TP_SL_CLOSE_GRACE
