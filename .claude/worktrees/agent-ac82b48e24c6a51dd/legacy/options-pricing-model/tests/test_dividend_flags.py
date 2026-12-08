"""Dividend yield q is flagged wherever it is assumed to be zero (roadmap item 8, issue #14).

Every result carries q_assumed_zero, and the visible note says q = 0 was assumed. Numeric output is
unchanged:
an omitted q is still priced as 0.
"""

import time
from datetime import date, timedelta
from unittest import mock

from options_platform.combined import resolve_dividend
from options_platform.data.market_data import OptionRow, Snapshot
from options_platform.domain import OptionType
from options_platform.web import app as web
from options_platform.web.app import IVRequest, PriceRequest


def _price_req(q):
    return PriceRequest(spot=42, strike=40, t=0.5, rate=0.1, vol=0.2, q=q, option_type="call")


def _snap(dividend_yield, dividend_source):
    return Snapshot(
        ticker="TST",
        fetched_at=time.time(),
        spot=50.0,
        risk_free_rate=0.04,
        realized_vol=0.2,
        expiry=None,
        rows=(OptionRow(50, OptionType.CALL, 1.0, 1.1, None, None),),
        dividend_yield=dividend_yield,
        dividend_source=dividend_source,
    )


def _q_notes(result):
    return [e for e in result["explanations"] if e["title"] == "Dividend yield used"]


# ---- /api/price ----


def test_price_omitted_q_is_flagged_and_still_priced_as_zero():
    omitted = web.price(_price_req(None))
    explicit_zero = web.price(_price_req(0.0))
    assert omitted["q_assumed_zero"] is True
    assert omitted["dividend_yield"] == 0.0
    assert omitted["dividend_source"].startswith("assumed 0")
    assert omitted["price"] == explicit_zero["price"]
    assert _q_notes(omitted)[0]["level"] == "warn" and "assumed 0" in _q_notes(omitted)[0]["text"]


def test_price_supplied_q_is_not_flagged():
    r = web.price(_price_req(0.02))
    assert r["q_assumed_zero"] is False
    assert r["dividend_yield"] == 0.02
    assert "as supplied" in r["dividend_source"]


def test_price_explicit_zero_is_supplied_not_assumed():
    r = web.price(_price_req(0.0))
    assert r["q_assumed_zero"] is False


# ---- /api/iv ----


def test_iv_success_carries_flag_and_price_is_unchanged_by_flag():
    omitted = web.implied_vol(
        IVRequest(market_price=4.0, spot=42, strike=40, t=0.5, rate=0.1, option_type="call")
    )
    zero = web.implied_vol(
        IVRequest(market_price=4.0, spot=42, strike=40, t=0.5, rate=0.1, q=0.0, option_type="call")
    )
    assert omitted["q_assumed_zero"] is True and omitted["dividend_yield"] == 0.0
    assert zero["q_assumed_zero"] is False
    assert omitted["iv"] == zero["iv"]


def test_iv_failure_branch_carries_flag():
    r = web.implied_vol(
        IVRequest(market_price=0.5, spot=42, strike=40, t=0.5, rate=0.1, option_type="call")
    )
    assert r["iv"] is None
    assert r["q_assumed_zero"] is True and r["dividend_yield"] == 0.0
    assert any("assumed 0" in e["text"] for e in _q_notes(r))


# ---- /api/market ----


def test_market_without_dividend_history_flags_q_assumed():
    adapter = mock.Mock()
    adapter.fetch.return_value = _snap(None, None)
    with mock.patch.object(web, "YFinanceAdapter", return_value=adapter):
        r = web.market("TST")
    assert r["q_assumed_zero"] is True
    assert r["dividend_yield"] is None
    note = next(e for e in r["explanations"] if e["title"] == "Dividend yield missing")
    assert note["level"] == "warn" and "q = 0 is assumed" in note["text"]


def test_market_with_sourced_yield_is_not_flagged():
    adapter = mock.Mock()
    adapter.fetch.return_value = _snap(0.012, "test source")
    with mock.patch.object(web, "YFinanceAdapter", return_value=adapter):
        r = web.market("TST")
    assert r["q_assumed_zero"] is False
    assert r["dividend_yield"] == 0.012 and r["dividend_source"] == "test source"


# ---- combined: resolve_dividend ----


def test_combined_resolve_dividend_prefers_caller_then_snapshot_then_assumed_zero():
    assert resolve_dividend(_snap(0.012, "snap"), 0.03) == (
        0.03,
        "as supplied by the caller",
        False,
    )
    assert resolve_dividend(_snap(0.012, "snap"), None) == (0.012, "snap", False)
    q, source, assumed = resolve_dividend(_snap(None, None), None)
    assert (q, assumed) == (0.0, True) and source.startswith("assumed 0")


# ---- /api/surface builder ----


class _Stamp:
    def __init__(self, d):
        self._d = d

    def date(self):
        return self._d


def _fake_ticker(dividends):
    tk = mock.Mock()
    tk.fast_info.last_price = 100.0
    tk.dividends = dividends
    tk.options = ()  # no expiries: the builder still reports q and its flag
    return tk


def test_surface_with_failed_dividend_history_flags_q_assumed():
    broken = mock.Mock()
    broken.items.side_effect = RuntimeError("no dividend feed")
    with mock.patch("yfinance.Ticker", return_value=_fake_ticker(broken)):
        data = web._build_surface_points("TST", 3, rate=0.04, q=None)
    assert data["q"] == 0.0 and data["q_assumed_zero"] is True
    assert data["q_source"].startswith("assumed 0")


def test_surface_non_payer_is_a_sourced_zero_not_assumed():
    with mock.patch("yfinance.Ticker", return_value=_fake_ticker({})):
        data = web._build_surface_points("TST", 3, rate=0.04, q=None)
    assert data["q"] == 0.0 and data["q_assumed_zero"] is False


def test_surface_with_dividend_history_is_not_flagged():
    recent = _Stamp(date.today() - timedelta(days=30))
    with mock.patch("yfinance.Ticker", return_value=_fake_ticker({recent: 0.5})):
        data = web._build_surface_points("TST", 3, rate=0.04, q=None)
    assert data["q_assumed_zero"] is False
    assert abs(data["q"] - 0.5 / 100.0) < 1e-12


def test_surface_supplied_q_is_not_flagged():
    with mock.patch("yfinance.Ticker", return_value=_fake_ticker({})):
        data = web._build_surface_points("TST", 3, rate=0.04, q=0.02)
    assert data["q_assumed_zero"] is False and data["q"] == 0.02
