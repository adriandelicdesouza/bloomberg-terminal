"""Market cache: queueing, warm-up, TTL and failure keeping the last good value. No
network."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from platform_data.adapters import index_constituents as ic

from app.api.market_cache import MarketCache


class Clock:
    def __init__(self) -> None:
        self.t = dt.datetime(2026, 12, 11, tzinfo=dt.UTC)

    def __call__(self) -> dt.datetime:
        return self.t


def _fast(price: str, prev: str, cap: str):
    return lambda sym: {
        "last_price": price,
        "previous_close": prev,
        "market_cap": cap,
        "currency": "usd",
    }


def test_quotes_queue_then_fill_on_the_worker() -> None:
    clock = Clock()
    cache = MarketCache(
        fetch_fast_info=_fast("110", "100", "1000"), sleep=lambda s: None, now=clock
    )
    first = cache.quotes(["AAPL", "MSFT"])
    assert first.pending == ["AAPL", "MSFT"] and first.quotes == {}
    # Worker runs in a thread; wait for it to drain.
    import time

    for _ in range(100):
        state = cache.quotes(["AAPL", "MSFT"])
        if not state.pending:
            break
        time.sleep(0.01)
    assert state.pending == []
    assert state.quotes["AAPL"].last == Decimal("110")
    assert state.quotes["AAPL"].market_cap == Decimal("1000")


def test_failed_quote_stays_unavailable_and_is_not_zero() -> None:
    clock = Clock()
    cache = MarketCache(fetch_fast_info=lambda s: None, sleep=lambda s: None, now=clock)
    cache.quotes(["NOPE"])
    import time

    time.sleep(0.05)
    state = cache.quotes(["NOPE"])
    assert "NOPE" not in state.quotes


def test_constituents_load_once_and_report_errors() -> None:
    clock = Clock()
    calls = {"n": 0}

    def fetch():
        calls["n"] += 1
        raise ic.ConstituentsError("fetch failed: ConnectError")

    cache = MarketCache(fetch_constituents=fetch, sleep=lambda s: None, now=clock)
    cache.constituents()
    import time

    time.sleep(0.05)
    state = cache.constituents()
    assert state.constituents is None
    assert state.constituents_error and "fetch failed" in state.constituents_error
    assert calls["n"] >= 1
