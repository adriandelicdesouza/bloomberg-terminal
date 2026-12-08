"""The implied-price endpoint builds a sensible distribution from a chain and rejects thin ones."""

from datetime import date, timedelta

import pytest
from fastapi import HTTPException

from options_platform.data.market_data import OptionRow, Snapshot
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price
from options_platform.web import app as web

SPOT, RATE, VOL = 100.0, 0.04, 0.25


def _snapshot(strikes, days=41):
    expiry = date.today() + timedelta(days=days)
    t = days / 365
    rows = []
    for k in strikes:
        for ot in (OptionType.CALL, OptionType.PUT):
            p = bsm_price(SPOT, k, t, RATE, VOL, ot, 0.0)
            rows.append(OptionRow(k, ot, p * 0.99, p * 1.01, p, VOL))
    return Snapshot("TEST", 0.0, SPOT, RATE, 0.2, expiry, tuple(rows), (), 0.0, "test")


class _Adapter:
    strikes = [70 + 2.5 * i for i in range(25)]

    def fetch(self, ticker, expiry=None):
        return _snapshot(self.strikes)


def test_implied_endpoint_returns_a_sensible_distribution(monkeypatch):
    monkeypatch.setattr(web, "YFinanceAdapter", _Adapter)
    web._cache.clear() if hasattr(web, "_cache") else None
    out = web._build_implied("TEST", None)
    assert out["median"] == pytest.approx(100.0, abs=2.0)
    assert 0.45 < out["prob_above_spot"] < 0.58
    p = out["percentiles"]
    assert p["5"] < p["25"] < out["median"] < p["75"] < p["95"]
    assert len(out["curve"]) > 50 and out["explanations"]
    assert out["usable_strikes"] >= 6


def test_implied_endpoint_rejects_a_thin_chain(monkeypatch):
    class Thin(_Adapter):
        strikes = [95.0, 100.0]

    monkeypatch.setattr(web, "YFinanceAdapter", Thin)
    with pytest.raises(HTTPException) as err:
        web._build_implied("TEST", None)
    assert err.value.status_code == 422
