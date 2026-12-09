"""Dividend yield in pricing, implied vol and density (#29)."""

import math
from datetime import date

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend import dividends, main


def test_bsm_call_with_and_without_dividends():
    from options_platform.domain import OptionType
    from options_platform.pricing.bsm import bsm_price

    # Values from the assessment, checked against an independent Black-Scholes
    # calculation.
    assert bsm_price(100, 100, 1, 0.05, 0.20, OptionType.CALL, 0.0) == pytest.approx(
        10.4506, abs=1e-4
    )
    assert bsm_price(100, 100, 1, 0.05, 0.20, OptionType.CALL, 0.03) == pytest.approx(
        8.6525, abs=1e-4
    )


def test_implied_vol_needs_the_dividend_yield():
    from options_platform.domain import OptionType
    from options_platform.pricing.bsm import bsm_price
    from options_platform.pricing.implied_vol import solve_implied_vol

    px = bsm_price(100, 100, 1, 0.05, 0.25, OptionType.CALL, 0.03)
    with_q = solve_implied_vol(
        px, lambda v: bsm_price(100, 100, 1, 0.05, v, OptionType.CALL, 0.03)
    )
    without_q = solve_implied_vol(
        px, lambda v: bsm_price(100, 100, 1, 0.05, v, OptionType.CALL, 0.0)
    )
    assert with_q == pytest.approx(0.25, abs=1e-6)
    assert without_q < 0.24  # ignoring q understates the vol


def test_density_forward_uses_q():
    from nd_geometry.option_combine import _bsm_call, option_density

    spot, r, t = 100.0, 0.04, 0.5
    # 50..150: wide enough that neither wing exceeds the package's 5% extrapolation cap
    # (#57).
    strikes = [50 + 2.5 * i for i in range(41)]
    for q in (0.0, 0.03):
        calls = [_bsm_call(spot, k, t, r, 0.25, q) for k in strikes]
        d = option_density(strikes, calls, spot, r, t, q)
        assert d.forward == pytest.approx(spot * math.exp((r - q) * t))
        assert d.mean() == pytest.approx(d.forward, rel=0.001)


def test_from_history_trailing_twelve_months():
    s = pd.Series(
        [0.5, 0.5, 0.5, 0.5, 0.5],
        index=pd.to_datetime(
            ["2025-08-01", "2025-12-01", "2026-03-01", "2026-06-01", "2026-09-01"]
        ),
    )
    d = dividends.from_history(s, 100.0, today=date(2026, 11, 23))
    assert (
        d["value"] == pytest.approx(0.02)
        and d["payments"] == 4
        and d["last_payment"] == "2026-09-01"
    )
    assert d["as_of"] == "2026-11-23"


def test_non_payer_is_zero_with_a_source_not_unknown():
    d = dividends.from_history(
        pd.Series([], dtype=float), 50.0, today=date(2026, 11, 23)
    )
    assert d["value"] == 0 and "no dividends" in d["source"]


def test_from_info_and_from_history_agree():
    info = {"trailingAnnualDividendRate": 2.0}
    s = pd.Series([1.0, 1.0], index=pd.to_datetime(["2026-03-01", "2026-09-01"]))
    a = dividends.from_info(info, 80.0)
    b = dividends.from_history(s, 80.0, today=date(2026, 11, 23))
    assert a["value"] == pytest.approx(b["value"]) == pytest.approx(0.025)


def test_provider_failure_is_unknown(monkeypatch):
    import sys
    import types

    class T:
        def __init__(self, t):
            pass

        @property
        def dividends(self):
            raise RuntimeError("down")

        fast_info = {"lastPrice": 10.0}

    mod = types.ModuleType("yfinance")
    mod.Ticker = T
    monkeypatch.setitem(sys.modules, "yfinance", mod)
    dividends._CACHE.clear()
    assert dividends.trailing_dividend_yield("XYZ", 10.0) is None


def test_price_endpoint_labels_assumed_zero():
    c = TestClient(main.app)
    body = {
        "spot": 100,
        "strike": 100,
        "t": 1,
        "rate": 0.05,
        "vol": 0.2,
        "option_type": "call",
    }
    r = c.post("/api/options/price", json=body).json()
    assert any(n["title"] == "Dividend yield assumed 0" for n in r["explanations"])
    r = c.post("/api/options/price", json={**body, "q": 0.03}).json()
    assert r["price"] == pytest.approx(8.6525, abs=1e-4)
    assert not any(n["title"] == "Dividend yield assumed 0" for n in r["explanations"])
