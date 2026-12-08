"""Spot fallback when yfinance fast_info lacks last_price (journal 2026-11-30: HTTP 500)."""

import json

import pandas as pd
import pytest
import yfinance
from tests.test_web_hardening import _get

import options_platform.web.app as web
from options_platform.web.app import SpotUnavailable, _cache, _rate_hits, _spot_price


class _FastInfo:
    def __init__(self, value=None, error=None):
        self._value, self._error = value, error

    @property
    def last_price(self):
        if self._error is not None:
            raise self._error
        return self._value


class _FakeTicker:
    def __init__(self, fast=None, closes=None, history_error=None):
        self.fast_info = fast
        self._closes = closes
        self._history_error = history_error
        self.options = ()
        self.dividends = pd.Series(dtype=float)

    def history(self, period="5d"):
        if self._history_error is not None:
            raise self._history_error
        return pd.DataFrame({"Close": self._closes if self._closes is not None else []})


@pytest.fixture(autouse=True)
def _reset_state():
    _cache.clear()
    _rate_hits.clear()
    yield
    _cache.clear()
    _rate_hits.clear()


def test_fast_info_ok_is_used_without_history():
    class NoHistory(_FakeTicker):
        def history(self, period="5d"):
            raise AssertionError("history must not be called when fast_info has a price")

    tk = NoHistory(fast=_FastInfo(value=5123.5))
    assert _spot_price(tk, "^GSPC") == 5123.5


@pytest.mark.parametrize(
    "err", [KeyError("currentTradingPeriod"), TypeError("None"), AttributeError("x")]
)
def test_fast_info_error_falls_back_to_last_close(err):
    tk = _FakeTicker(fast=_FastInfo(error=err), closes=[5100.0, float("nan"), 5110.25])
    assert _spot_price(tk, "^GSPC") == 5110.25


def test_non_finite_or_non_positive_fast_info_falls_back():
    tk = _FakeTicker(fast=_FastInfo(value=float("nan")), closes=[42.0])
    assert _spot_price(tk, "XYZ") == 42.0
    tk = _FakeTicker(fast=_FastInfo(value=0.0), closes=[43.0])
    assert _spot_price(tk, "XYZ") == 43.0


def test_both_failing_raises_spot_unavailable():
    tk = _FakeTicker(fast=_FastInfo(error=KeyError("currentTradingPeriod")), closes=[])
    with pytest.raises(SpotUnavailable) as info:
        _spot_price(tk, "SPX")
    assert info.value.ticker == "SPX"
    assert "price data unavailable for SPX" in str(info.value)


def test_history_exception_also_raises_spot_unavailable():
    tk = _FakeTicker(fast=_FastInfo(error=KeyError("k")), history_error=RuntimeError("network"))
    with pytest.raises(SpotUnavailable):
        _spot_price(tk, "SPX")


def test_quote_endpoint_uses_fallback(monkeypatch):
    monkeypatch.setattr(web, "_quote_from_terminal", lambda ticker: None)
    monkeypatch.setattr(
        yfinance,
        "Ticker",
        lambda t: _FakeTicker(fast=_FastInfo(error=KeyError("currentTradingPeriod")), closes=[7.5]),
    )
    status, _, body = _get("/api/quote/AAPL")
    assert status == 200
    assert json.loads(body)["price"] == 7.5


def test_surface_endpoint_returns_503_json_when_spot_unavailable(monkeypatch):
    monkeypatch.setattr(
        yfinance,
        "Ticker",
        lambda t: _FakeTicker(fast=_FastInfo(error=KeyError("currentTradingPeriod")), closes=[]),
    )
    status, _, body = _get("/api/surface/AAPL")
    assert status == 503
    assert json.loads(body) == {"detail": "price data unavailable for AAPL"}


def test_quote_endpoint_both_failing_returns_503(monkeypatch):
    monkeypatch.setattr(web, "_quote_from_terminal", lambda ticker: None)
    monkeypatch.setattr(
        yfinance,
        "Ticker",
        lambda t: _FakeTicker(fast=_FastInfo(error=KeyError("k")), closes=[]),
    )
    status, _, _ = _get("/api/quote/SPX")
    assert status == 503
