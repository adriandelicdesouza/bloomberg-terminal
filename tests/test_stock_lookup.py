"""Stock lookup resilience (#9, #10) and missing SEC data (#11, #23), with a fake
yfinance."""

import sys
import types

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend import main


class FakeFast(dict):
    def __getattr__(self, k):
        if k in self:
            return self[k]
        raise AttributeError(k)


def fake_yf(
    monkeypatch, *, info=None, info_error=None, fast=None, hist=None, hist_error=None
):
    class T:
        def __init__(self, ticker, session=None):
            self.ticker = ticker
            self.fast_info = FakeFast(fast or {})

        @property
        def info(self):
            if info_error:
                raise info_error
            return info or {}

        def history(self, period="1mo", interval="1d", timeout=10):
            if hist_error:
                raise hist_error
            return hist if hist is not None else pd.DataFrame({"Close": []})

    mod = types.ModuleType("yfinance")
    mod.Ticker = T
    monkeypatch.setitem(sys.modules, "yfinance", mod)
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(main, "cache_set", lambda *a: None)


HIST = pd.DataFrame(
    {"Close": [100.0, 102.0]}, index=pd.to_datetime(["2026-11-19", "2026-11-20"])
)


@pytest.fixture
def client():
    return TestClient(main.app, raise_server_exceptions=False)


# ── #23 lookup_cik and exchange suffixes ──────────────────────────────────────
@pytest.fixture
def cik_map(monkeypatch):
    monkeypatch.setattr(
        main,
        "_CIK_MAP",
        {"RY": "0001000275", "BRK-B": "0001067983", "AAPL": "0000320193"},
    )


@pytest.mark.parametrize(
    "ticker,cik",
    [
        ("RY", "0001000275"),
        ("BRK.B", "0001067983"),
        ("aapl", "0000320193"),
        ("RY.TO", None),
        ("VOD.L", None),
        ("BBD.B", None),
    ],
)
def test_lookup_cik_with_suffixes(cik_map, ticker, cik):
    assert main.lookup_cik(ticker) == cik


def test_exchange_suffix():
    assert main.exchange_suffix("RY.TO") == ("TO", "Toronto (TSX)")
    assert (
        main.exchange_suffix("BRK.B") is None and main.exchange_suffix("AAPL") is None
    )


# ── #11 missing SEC data: specific responses, not a generic 503 ───────────────
def _dcf_with(monkeypatch, sec):
    from tests.test_dcf_historical_periods import FakeTicker

    mod = types.ModuleType("yfinance")
    mod.Ticker = FakeTicker
    monkeypatch.setitem(sys.modules, "yfinance", mod)
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(main, "cache_set", lambda *a: None)
    monkeypatch.setattr(main, "fetch_sec_historicals", sec)
