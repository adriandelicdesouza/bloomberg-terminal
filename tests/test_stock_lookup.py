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


def test_detail_success(client, monkeypatch):
    fake_yf(
        monkeypatch,
        info={
            "longName": "Acme",
            "currentPrice": 102.0,
            "previousClose": 100.0,
            "currency": "USD",
            "trailingPE": 20,
            "sector": "Tech",
            "trailingAnnualDividendRate": 2.04,
        },
    )
    r = client.get("/api/stock/ACME")
    assert r.status_code == 200
    d = r.json()
    assert (
        d["name"] == "Acme"
        and d["change_pct"] == pytest.approx(2.0)
        and d["partial"] is False
    )
    assert d["dividend_yield"]["value"] == pytest.approx(0.02)


def test_info_failure_falls_back_to_quote(client, monkeypatch):
    fake_yf(
        monkeypatch,
        info_error=RuntimeError("401 Unauthorized"),
        fast={"last_price": 102.0, "currency": "CAD"},
        hist=HIST,
    )
    r = client.get("/api/stock/RY.TO")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["price"] == pytest.approx(102.0) and d["change_pct"] == pytest.approx(2.0)
    assert (
        d["currency"] == "CAD"
        and d["partial"] is True
        and d["sector"] is None
        and d["warnings"]
    )
    assert "401" not in r.text  # provider error text stays in the log


def test_unknown_ticker_is_404(client, monkeypatch):
    fake_yf(monkeypatch, info_error=RuntimeError("404"), fast={})
    r = client.get("/api/stock/NOPE")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "unknown_ticker"


def test_history_failure_is_reported_separately(client, monkeypatch):
    fake_yf(
        monkeypatch,
        info={
            "longName": "Acme",
            "currentPrice": 1.0,
            "previousClose": 1.0,
            "currency": "USD",
        },
        hist_error=RuntimeError("timeout"),
    )
    assert client.get("/api/stock/ACME").status_code == 200  # detail still works
    r = client.get("/api/stock/ACME/history")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "provider_error"
    assert "timeout" not in r.text


def test_empty_history_is_404(client, monkeypatch):
    fake_yf(monkeypatch, hist=pd.DataFrame({"Close": []}))
    r = client.get("/api/stock/ACME/history")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "no_history"


def test_frontend_isolates_detail_and_history():
    src = open(main.BASE_DIR / "frontend" / "index.html").read()
    body = src[
        src.index("async function lookupStock()") : src.index(
            "function renderStockChart("
        )
    ]
    assert "Promise.allSettled" in body and "Promise.all(" not in body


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


def test_tsx_listing_gets_a_not_supported_message(client, monkeypatch, cik_map):
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    r = client.get("/api/dcf/RY.TO")
    assert r.status_code == 422
    d = r.json()["detail"]
    assert (
        d["code"] == "non_us_listing"
        and "Toronto" in d["message"]
        and "RY" in d["message"]
    )


def test_unregistered_ticker_is_404(client, monkeypatch, cik_map):
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    r = client.get("/api/dcf/ZZZZ")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_sec_registered"


def test_sec_filer_without_usgaap_revenue_is_422(client, monkeypatch):
    _dcf_with(
        monkeypatch,
        lambda t: {
            "revenue": {},
            "ebit": {},
            "da": {},
            "capex": {},
            "tax": {},
            "pretax": {},
        },
    )
    r = client.get("/api/dcf/TSLA")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "no_sec_financials"


def test_sec_outage_is_503_with_code(client, monkeypatch, cik_map):
    def down(cik):
        raise OSError("connection reset")

    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(main, "fetch_sec_company_facts", down)
    r = client.get("/api/dcf/AAPL")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "sec_unavailable"
    assert "connection reset" not in r.text


def test_stock_detail_unaffected_by_missing_sec_data(client, monkeypatch):
    fake_yf(
        monkeypatch,
        info={
            "longName": "Tesla",
            "currentPrice": 300.0,
            "previousClose": 290.0,
            "currency": "USD",
        },
    )
    assert client.get("/api/stock/TSLA").status_code == 200
