"""Dividend yield handling (issue #14): sourced from the snapshot, never silently zero."""

import json
import time
from datetime import date

import pytest

from options_platform.data.market_data import (
    OptionRow,
    Snapshot,
    YFinanceAdapter,
    trailing_dividend_yield,
)
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price
from options_platform.pricing.implied_vol import solve_implied_vol
from options_platform.web.app import IVRequest, implied_vol

AS_OF = date(2026, 11, 12)


def test_trailing_yield_sums_only_the_last_365_days():
    divs = [
        (date(2025, 11, 1), 9.0),  # outside the window: 376 days before as_of
        (date(2025, 11, 20), 0.25),  # inside
        (date(2026, 5, 20), 0.25),  # inside
        (date(2026, 11, 12), 0.25),  # the as_of day itself is included
    ]
    assert trailing_dividend_yield(divs, spot=100.0, as_of=AS_OF) == pytest.approx(0.0075)


def test_non_payer_has_a_real_zero_and_unknown_spot_has_none():
    assert trailing_dividend_yield([], spot=100.0, as_of=AS_OF) == 0.0
    assert trailing_dividend_yield([(date(2026, 5, 1), 1.0)], spot=None, as_of=AS_OF) is None


def test_dividend_payer_round_trip_differs_from_q_zero():
    # A 3% yield: the vol that reproduces a price under q=3% is recovered only when q=3% is used.
    s, k, t, r, vol, q = 100.0, 100.0, 0.5, 0.04, 0.25, 0.03
    price = bsm_price(s, k, t, r, vol, OptionType.CALL, q)
    iv_with_q = solve_implied_vol(price, lambda v: bsm_price(s, k, t, r, v, OptionType.CALL, q))
    iv_without_q = solve_implied_vol(
        price, lambda v: bsm_price(s, k, t, r, v, OptionType.CALL, 0.0)
    )
    assert iv_with_q == pytest.approx(vol, abs=1e-6)
    assert abs(iv_without_q - vol) > 0.005


def test_iv_endpoint_says_q_was_assumed_when_omitted():
    r = implied_vol(
        IVRequest(market_price=4.0, spot=42, strike=40, t=0.5, rate=0.1, option_type="call")
    )
    notes = [e for e in r["explanations"] if e["title"] == "Dividend yield used"]
    assert notes and notes[0]["level"] == "warn"
    assert "assumed 0" in notes[0]["text"]


def test_iv_endpoint_says_q_as_supplied():
    r = implied_vol(
        IVRequest(market_price=4.0, spot=42, strike=40, t=0.5, rate=0.1, q=0.02, option_type="call")
    )
    notes = [e for e in r["explanations"] if e["title"] == "Dividend yield used"]
    assert notes and "as supplied" in notes[0]["text"] and "2.0000%" in notes[0]["text"]


def test_old_cache_entries_without_dividend_fields_still_load(tmp_path):
    adapter = YFinanceAdapter(cache_dir=tmp_path, ttl_seconds=3600)
    payload = {
        "ticker": "OLD",
        "fetched_at": time.time(),
        "spot": 10.0,
        "risk_free_rate": 0.04,
        "realized_vol": 0.2,
        "expiry": None,
        "rows": [],
        "notes": [],
    }
    (tmp_path / "OLD_nearest.json").write_text(json.dumps(payload))
    snap = adapter._read_cache("OLD_nearest")
    assert snap is not None and snap.dividend_yield is None and snap.dividend_source is None


def test_snapshot_dividend_fields_round_trip(tmp_path):
    adapter = YFinanceAdapter(cache_dir=tmp_path, ttl_seconds=3600)
    snap = Snapshot(
        ticker="PAY",
        fetched_at=time.time(),
        spot=50.0,
        risk_free_rate=0.04,
        realized_vol=0.2,
        expiry=None,
        rows=(OptionRow(50, OptionType.CALL, 1.0, 1.1, None, None),),
        dividend_yield=0.012,
        dividend_source="test",
    )
    adapter._write_cache("PAY_nearest", snap)
    back = adapter._read_cache("PAY_nearest")
    assert back.dividend_yield == pytest.approx(0.012) and back.dividend_source == "test"
