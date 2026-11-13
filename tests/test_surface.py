"""Volatility surface points: moneyness band, quote rule and IV range (issues #4 and #5)."""

from datetime import date, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
import yfinance

from options_platform.data.quotes import SURFACE_IV_RANGE, SURFACE_MONEYNESS_BAND
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price
from options_platform.web import app as web

SPOT = 100.0
VOL = 0.30
RATE = 0.04
# Exactly one year out, so the quotes priced at t=1.0 are consistent with the surface's dte / 365.
EXPIRY = (date.today() + timedelta(days=365)).isoformat()


def _mid(strike, kind):
    return bsm_price(SPOT, strike, 1.0, RATE, VOL, kind, 0.0)


def _calls():
    rows = []
    for k in (100.0, 105.0, 110.0, 120.0, 150.0, 200.0):
        m = _mid(k, OptionType.CALL)
        rows.append({"strike": k, "bid": m * 0.98, "ask": m * 1.02})
    # Zero-bid quote inside the band: the quote rule rejects it (the last trade is never a mid).
    rows.append({"strike": 115.0, "bid": 0.0, "ask": 0.14})
    # In-band call with a 40% spread on the mid: above the 25% limit, rejected.
    rows.append(
        {
            "strike": 130.0,
            "bid": 0.8 * _mid(130.0, OptionType.CALL),
            "ask": 1.2 * _mid(130.0, OptionType.CALL),
        }
    )
    # Penny quote far above spot, as in the NFLX 2027-01-15 chain: outside the band.
    rows.append({"strike": 2340.0, "bid": 0.0, "ask": 0.14})
    return pd.DataFrame(rows)


def _puts():
    rows = []
    for k in (60.0, 80.0, 90.0, 95.0):
        m = _mid(k, OptionType.PUT)
        rows.append({"strike": k, "bid": m * 0.98, "ask": m * 1.02})
    # Wide in-band put: bid 0.05, ask 0.20 is a 120% spread on the mid, rejected by the quote rule.
    rows.append({"strike": 65.0, "bid": 0.05, "ask": 0.20})
    return pd.DataFrame(rows)


class _FakeTicker:
    def __init__(self, symbol):
        self.fast_info = SimpleNamespace(last_price=SPOT)
        self.options = (EXPIRY,)

    def option_chain(self, expiry):
        return SimpleNamespace(calls=_calls(), puts=_puts())


@pytest.fixture
def fake_yf(monkeypatch):
    monkeypatch.setattr(yfinance, "Ticker", _FakeTicker)


def test_surface_points_stay_in_band_and_vol_range(fake_yf):
    data = web._build_surface_points("FAKE", n_expiries=1, rate=RATE, q=0.0)
    lo, hi = SURFACE_MONEYNESS_BAND[0] * SPOT, SURFACE_MONEYNESS_BAND[1] * SPOT
    assert data["points"], "expected some surface points"
    for strike, _, iv in data["points"]:
        assert lo <= strike <= hi
        assert SURFACE_IV_RANGE[0] <= iv <= SURFACE_IV_RANGE[1]


def test_surface_round_trips_the_flat_vol_inside_the_band(fake_yf):
    data = web._build_surface_points("FAKE", n_expiries=1, rate=RATE, q=0.0)
    for _, _, iv in data["points"]:
        assert iv == pytest.approx(VOL, abs=1e-4)


def _single_call_ticker(strike, price):
    """A ticker whose only call is at `strike` with a 2% wide market around `price`."""
    calls = pd.DataFrame([{"strike": strike, "bid": price * 0.99, "ask": price * 1.01}])

    class _Ticker(_FakeTicker):
        def option_chain(self, expiry):
            return SimpleNamespace(calls=calls, puts=_puts().iloc[:0])

    return _Ticker


def test_vol_above_range_is_dropped_and_counted(monkeypatch):
    # ATM call priced at 250% vol: solvable, but above SURFACE_IV_RANGE, so it must not be plotted.
    price = bsm_price(SPOT, 100.0, 1.0, RATE, 2.5, OptionType.CALL, 0.0)
    monkeypatch.setattr(yfinance, "Ticker", _single_call_ticker(100.0, price))
    data = web._build_surface_points("FAKE", n_expiries=1, rate=RATE, q=0.0)
    assert data["points"] == []
    assert data["slices"][0]["dropped"] == {"vol outside range": 1}


def test_vol_below_range_is_dropped_and_counted(monkeypatch):
    # ATM call priced at 1% vol: solvable, but below SURFACE_IV_RANGE, so it must not be plotted.
    price = bsm_price(SPOT, 100.0, 1.0, RATE, 0.01, OptionType.CALL, 0.0)
    monkeypatch.setattr(yfinance, "Ticker", _single_call_ticker(100.0, price))
    data = web._build_surface_points("FAKE", n_expiries=1, rate=RATE, q=0.0)
    assert data["points"] == []
    assert data["slices"][0]["dropped"] == {"vol outside range": 1}


def test_dropped_quotes_are_counted_by_reason(fake_yf):
    data = web._build_surface_points("FAKE", n_expiries=1, rate=RATE, q=0.0)
    dropped = data["slices"][0]["dropped"]
    assert dropped.get("zero bid or ask", 0) >= 1  # the in-band zero-bid call at 115
    assert (
        dropped.get("spread wider than 25% of mid", 0) >= 2
    )  # the wide in-band put at 65 and the call at 130
    assert dropped.get("outside moneyness band", 0) >= 1  # the 200 call and the 2340 call
