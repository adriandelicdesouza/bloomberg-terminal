"""Yahoo quote adapter: delayed snapshots and security lookup, with yfinance faked.

No network: ``yfinance`` is replaced in ``sys.modules`` for each test. Provenance is the
source label and the fetch time on every returned row.
"""

from __future__ import annotations

import datetime as dt
import sys
import types
from decimal import Decimal

import pytest
from platform_data.adapters import yahoo_quote as yq


class _FastInfo:
    def __init__(self, last=None, volume=None, currency="usd"):
        self.last_price = last
        self.last_volume = volume
        self.currency = currency


def _fake_yfinance(monkeypatch, fast, info=None, raises=False):
    class Ticker:
        def __init__(self, symbol):
            if raises:
                raise RuntimeError("network down")
            self.fast_info = fast
            self.info = info or {}

    module = types.SimpleNamespace(Ticker=Ticker)
    monkeypatch.setitem(sys.modules, "yfinance", module)


def test_source_label_and_terms_are_recorded() -> None:
    assert yq.SOURCE == "yahoo:yfinance"
    assert yq.TERMS_CHECKED


def test_fetch_quote_returns_delayed_snapshot_with_fetch_time(monkeypatch) -> None:
    _fake_yfinance(monkeypatch, _FastInfo(last=101.5, volume=2000, currency="usd"))
    q = yq.fetch_quote("ABC")
    assert q is not None
    assert q.symbol == "ABC"
    assert q.last == Decimal("101.5")
    assert q.volume == Decimal("2000")
    assert q.currency == "USD"
    assert q.fetched_at.tzinfo is not None
    assert q.fetched_at <= dt.datetime.now(dt.UTC)


@pytest.mark.parametrize("last", [None, 0, -3, "nan", "not-a-number"])
def test_fetch_quote_without_a_usable_price_is_unavailable(monkeypatch, last) -> None:
    _fake_yfinance(monkeypatch, _FastInfo(last=last))
    assert yq.fetch_quote("ABC") is None


def test_fetch_quote_swallows_provider_errors(monkeypatch) -> None:
    _fake_yfinance(monkeypatch, _FastInfo(last=5), raises=True)
    assert yq.fetch_quote("ABC") is None


def test_lookup_security_rejects_malformed_symbols_without_calling_yahoo(
    monkeypatch,
) -> None:
    called = []

    class Ticker:
        def __init__(self, symbol):
            called.append(symbol)

    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=Ticker))
    assert yq.lookup_security("bad symbol!") is None
    assert yq.lookup_security("") is None
    assert called == []


def test_lookup_security_needs_a_live_price_and_a_name(monkeypatch) -> None:
    _fake_yfinance(
        monkeypatch,
        _FastInfo(last=None),
        info={"longName": "Typo Corp"},
    )
    assert yq.lookup_security("TYPO") is None

    _fake_yfinance(
        monkeypatch,
        _FastInfo(last=12.0, currency="cad"),
        info={"longName": "Real Corp"},
    )
    sec = yq.lookup_security(" real ")
    assert sec is not None
    assert sec.symbol == "REAL"
    assert sec.name == "Real Corp"
    assert sec.currency == "CAD"
