"""Index shorthand normalization (SPX -> ^GSPC) and its use at the ticker endpoints."""

import sys
import types

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.symbols import normalize_symbol


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("SPX", "^GSPC"),
        ("spx", "^GSPC"),
        (" Spx ", "^GSPC"),
        ("GSPC", "^GSPC"),
        ("NDX", "^NDX"),
        ("IXIC", "^IXIC"),
        ("COMP", "^IXIC"),
        ("comp", "^IXIC"),
        ("DJI", "^DJI"),
        ("DJIA", "^DJI"),
        ("RUT", "^RUT"),
        ("VIX", "^VIX"),
        ("TSX", "^GSPTSE"),
        ("gsptse", "^GSPTSE"),
    ],
)
def test_aliases_map_case_insensitively(raw, expected):
    assert normalize_symbol(raw) == expected


@pytest.mark.parametrize(
    "raw", ["AAPL", "aapl", "XIU.TO", "BTC-USD", "^GSPC", "^ndx", "", "SPXL"]
)
def test_other_symbols_pass_through_unchanged(raw):
    assert normalize_symbol(raw) == raw


@pytest.fixture
def seen(monkeypatch):
    """Fake yfinance that records every symbol it is asked for."""
    calls = []

    class T:
        def __init__(self, ticker, session=None):
            calls.append(ticker)
            self.fast_info = {}

        @property
        def info(self):
            return {"currentPrice": 5000.0, "previousClose": 4990.0, "currency": "USD"}

        def history(self, period="1mo", interval="1d", timeout=10):
            return pd.DataFrame(
                {"Close": [4990.0, 5000.0]},
                index=pd.to_datetime(["2026-11-30", "2026-12-01"]),
            )

    mod = types.ModuleType("yfinance")
    mod.Ticker = T
    monkeypatch.setitem(sys.modules, "yfinance", mod)
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(main, "cache_set", lambda *a: None)
    return calls


def test_stock_endpoint_maps_spx_before_yfinance(seen):
    client = TestClient(main.app, raise_server_exceptions=False)
    r = client.get("/api/stock/spx")
    assert r.status_code == 200
    assert r.json()["ticker"] == "^GSPC"
    assert "^GSPC" in seen and "SPX" not in seen


def test_stock_history_endpoint_maps_spx(seen):
    client = TestClient(main.app, raise_server_exceptions=False)
    r = client.get("/api/stock/SPX/history")
    assert r.status_code == 200
    assert r.json()["ticker"] == "^GSPC"
    assert "^GSPC" in seen and "SPX" not in seen


def test_market_history_endpoint_maps_spx(seen):
    client = TestClient(main.app, raise_server_exceptions=False)
    r = client.get("/api/market/history/SPX?period=1mo")
    assert r.status_code == 200
    assert r.json()["ticker"] == "^GSPC"
    assert "^GSPC" in seen and "SPX" not in seen


def test_failed_lookup_is_clean_error_not_crash(monkeypatch):
    """Upstream failures for the mapped symbol give the existing clean 404, not a
    500."""

    class NoData:
        def __init__(self, ticker, session=None):
            self.fast_info = {}

        @property
        def info(self):
            raise RuntimeError("upstream info failed")

        def history(self, period="1mo", interval="1d", timeout=10):
            raise RuntimeError("upstream history failed")

    mod = types.ModuleType("yfinance")
    mod.Ticker = NoData
    monkeypatch.setitem(sys.modules, "yfinance", mod)
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(main, "cache_set", lambda *a: None)
    client = TestClient(main.app, raise_server_exceptions=False)
    r = client.get("/api/stock/SPX")
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "unknown_ticker"
