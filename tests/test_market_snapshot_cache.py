"""HEAT market cache persisted in Postgres: hydrate on start, persist on fetch, and
the worker warm job. Pure tests with a fake store and fake fetchers; no network and no
database.
"""

import datetime as dt
from decimal import Decimal

from platform_data.adapters import index_constituents as ic
from platform_data.adapters import quote_snapshot as qs

from app.api.market_cache import MarketCache
from app.market_store import INDEX_SP500
from app.worker import market_warm

T0 = dt.datetime(2026, 12, 12, 14, 0, tzinfo=dt.UTC)


def _constituent(sym: str) -> ic.Constituent:
    return ic.Constituent(
        symbol=sym,
        yahoo_symbol=sym.replace(".", "-"),
        name=f"{sym} Inc",
        sector="Information Technology",
        source="wikipedia:S&P 500 constituents",
        fetched_at=T0,
    )


def _snap(sym: str, price: str, cap: str) -> qs.QuoteSnapshot:
    return qs.QuoteSnapshot(
        symbol=sym,
        last=Decimal(price),
        previous_close=Decimal(price),
        market_cap=Decimal(cap),
        currency="USD",
        source=qs.SOURCE,
        fetched_at=T0,
    )


class FakeStore:
    def __init__(self, constituents=None, quotes=None):
        self.constituents = constituents
        self.quotes = quotes or {}
        self.saved_constituents = []
        self.saved_quotes = []
        self.history = {}
        self.saved_history = []

    def load_constituents(self, index_name):
        assert index_name == INDEX_SP500
        return self.constituents

    def load_quotes(self):
        return dict(self.quotes)

    def save_constituents(self, index_name, rows, fetched_at):
        self.saved_constituents.append((index_name, list(rows), fetched_at))

    def save_quotes(self, snaps):
        self.saved_quotes.extend(snaps)

    def load_history(self):
        return dict(self.history)

    def save_history(self, symbol, closes, fetched_at):
        self.saved_history.append((symbol, list(closes)))


def _no_fetch(*_args, **_kwargs):
    raise AssertionError("upstream must not be called when the store has data")


def test_cache_serves_stored_constituents_and_quotes_without_fetching():
    store = FakeStore(
        constituents=([_constituent("AAPL")], T0),
        quotes={"AAPL": _snap("AAPL", "200", "3000000000000")},
    )
    cache = MarketCache(
        fetch_constituents=_no_fetch,
        fetch_fast_info=_no_fetch,
        fetch_history=lambda syms: {},
        sleep=lambda _s: None,
        now=lambda: T0,
        store=store,
    )
    state = cache.constituents()
    assert state.constituents is not None
    assert [c.symbol for c in state.constituents] == ["AAPL"]
    quotes = cache.quotes(["AAPL"]).quotes
    assert quotes["AAPL"].market_cap == Decimal("3000000000000")


def test_cache_survives_a_store_that_fails_on_load():
    class Broken(FakeStore):
        def load_constituents(self, index_name):
            raise RuntimeError("db down")

    cache = MarketCache(
        fetch_constituents=lambda: [_constituent("MSFT")],
        fetch_fast_info=lambda sym: None,
        fetch_history=lambda syms: {},
        sleep=lambda _s: None,
        now=lambda: T0,
        store=Broken(),
    )
    cache.constituents()  # the load error is logged, not raised
    assert cache._hydrated is False  # retried on the next call


def test_fetched_constituents_are_persisted():
    store = FakeStore()
    cache = MarketCache(
        fetch_constituents=lambda: [_constituent("MSFT")],
        fetch_fast_info=lambda sym: None,
        fetch_history=lambda syms: {},
        sleep=lambda _s: None,
        now=lambda: T0,
        store=store,
    )
    cache._load_constituents()
    assert store.saved_constituents and store.saved_constituents[0][0] == INDEX_SP500
    assert [c.symbol for c in store.saved_constituents[0][1]] == ["MSFT"]


def test_warm_saves_list_and_priced_quotes_and_skips_unpriced():
    store = FakeStore()
    prices = {"AAPL": {"last_price": 200, "market_cap": 3e12, "currency": "USD"}}
    counts = market_warm.warm(
        store,
        fetch_constituents=lambda: [_constituent("AAPL"), _constituent("BRK.B")],
        fetch_fast_info=lambda sym: prices.get(sym),
        sleep=lambda _s: None,
        now=lambda: T0,
        fetch_history=lambda chunk: {},
    )
    assert counts == {
        "constituents": 2,
        "history_saved": 0,
        "quotes_saved": 1,
        "quotes_unavailable": 1,
    }
    assert [s.symbol for s in store.saved_quotes] == ["AAPL"]


def test_warm_falls_back_to_stored_list_when_constituent_fetch_fails():
    def boom():
        raise ic.ConstituentsError("wikipedia down")

    store = FakeStore(constituents=([_constituent("NVDA")], T0))
    counts = market_warm.warm(
        store,
        fetch_constituents=boom,
        fetch_fast_info=lambda sym: {"last_price": 1, "market_cap": 1e9},
        sleep=lambda _s: None,
        now=lambda: T0,
        fetch_history=lambda chunk: {},
    )
    assert counts["quotes_saved"] == 1
    assert store.saved_constituents == []  # the stored list is kept, not overwritten


def test_cache_hydrates_stored_price_history_so_quotes_are_ok_at_once():
    closes = [
        (dt.date(2026, 12, 10), Decimal("340")),
        (dt.date(2026, 12, 11), Decimal("338")),
    ]
    store = FakeStore(
        constituents=([_constituent("AAPL")], T0),
        quotes={"AAPL": _snap("AAPL", "338", "4900000000000")},
    )
    store.history = {"AAPL": (T0, closes)}
    cache = MarketCache(
        fetch_constituents=_no_fetch,
        fetch_fast_info=_no_fetch,
        fetch_history=_no_fetch,
        sleep=lambda _s: None,
        now=lambda: T0,
        store=store,
    )
    state = cache.quotes(["AAPL"])
    assert state.history["AAPL"] == closes
    assert state.history_pending == []


def test_warm_saves_price_history_in_batches():
    store = FakeStore()
    seen = []

    def fake_history(chunk):
        seen.append(list(chunk))
        return {sym: [(dt.date(2026, 12, 11), Decimal("10"))] for sym in chunk}

    market_warm.warm(
        store,
        fetch_constituents=lambda: [_constituent("AAPL"), _constituent("MSFT")],
        fetch_fast_info=lambda sym: None,
        sleep=lambda _s: None,
        now=lambda: T0,
        fetch_history=fake_history,
    )
    assert seen == [["AAPL", "MSFT"]]
    assert [s for s, _ in store.saved_history] == ["AAPL", "MSFT"]
