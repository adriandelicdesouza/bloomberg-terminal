"""Tests for GET /instruments/{id}/etf and etf_value (#606)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

from platform_data.adapters.yahoo_quote import FundProfile

from app.api.routers import instruments


def test_etf_value_maps_fields_and_missing_sections():
    now = dt.datetime(2026, 12, 12, 12, 0, tzinfo=dt.UTC)
    fund = FundProfile(
        symbol="SPY",
        fetched_at=now,
        expense_ratio=Decimal("0.000945"),
        aum=Decimal("600000000000"),
        nav=Decimal("590.25"),
        last_price=Decimal("590.95"),
        premium_discount=Decimal("0.0012"),
        distribution_yield=Decimal("0.0124"),
        category="Large Blend",
        fund_family="SPDR State Street Global Advisors",
        benchmark_index=None,
        top_holdings=(("AAPL", "Apple Inc.", Decimal("0.0715")),),
        sector_weights=(("Technology", Decimal("0.3125")),),
    )
    out = instruments.etf_value(fund, "yfinance", "2026-12-12T12:00:00Z")
    assert out["expense_ratio"]["status"] == "ok"
    assert out["expense_ratio"]["value"] == "0.000945"
    assert out["aum"]["value"] == "600000000000"
    assert out["nav"]["value"] == "590.25"
    assert out["premium_discount"]["value"] == "0.0012"
    assert out["distribution_yield"]["value"] == "0.0124"
    assert out["benchmark_index"]["status"] == "unavailable"
    assert out["top_holdings"]["status"] == "ok"
    assert out["top_holdings"]["value"] == [
        {"symbol": "AAPL", "name": "Apple Inc.", "weight": "0.0715"}
    ]
    assert out["sector_weights"]["status"] == "ok"
    assert out["sector_weights"]["value"] == [
        {"sector": "Technology", "weight": "0.3125"}
    ]

    empty = FundProfile(symbol="SPY", fetched_at=now)
    empty_out = instruments.etf_value(empty, "yfinance", "2026-12-12T12:00:00Z")
    assert empty_out["top_holdings"]["status"] == "unavailable"
    assert empty_out["sector_weights"]["status"] == "unavailable"
    assert empty_out["expense_ratio"]["status"] == "unavailable"


def test_instrument_etf_rejects_non_etf_and_returns_fund(monkeypatch):
    class FakeSession:
        def __init__(self, inst):
            self._inst = inst

        def get(self, _model, _id):
            return self._inst

    equity = SimpleNamespace(kind="equity", display_symbol="AAPL")
    res = instruments.instrument_etf(1, FakeSession(equity))
    assert res["status"] == "unavailable"
    assert res["reason"] == "not an ETF"

    now = dt.datetime(2026, 12, 12, 12, 0, tzinfo=dt.UTC)
    fund = FundProfile(
        symbol="SPY",
        fetched_at=now,
        expense_ratio=Decimal("0.0009"),
    )
    monkeypatch.setattr(
        "platform_data.adapters.yahoo_quote.lookup_fund", lambda _sym: fund
    )
    etf = SimpleNamespace(kind="etf", display_symbol="SPY")
    res_etf = instruments.instrument_etf(2, FakeSession(etf))
    assert res_etf["status"] == "ok"
    assert res_etf["value"]["expense_ratio"]["value"] == "0.0009"
