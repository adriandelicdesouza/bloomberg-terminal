import datetime as dt
import json
import math

import pytest

from options_platform.analytics.vol_diagnostic import _solve_quote_iv, build_surface
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price as shared_bsm_price
from options_platform.pricing.implied_vol import solve_implied_vol

AS_OF = dt.date(2026, 11, 14)
S, R, Q = 100.0, 0.04, 0.01


def _clean_chain():
    rows = []
    for days in (30, 90):
        exp = AS_OF + dt.timedelta(days=days)
        T = days / 365.0
        F = S * math.exp((R - Q) * T)
        for K in (90.0, 95.0, 100.0, 105.0, 110.0):
            k = math.log(K / F)
            sigma = 0.20 - 0.08 * k + 0.6 * k * k
            for typ in ("call", "put"):
                ot = OptionType.CALL if typ == "call" else OptionType.PUT
                px = shared_bsm_price(S, K, T, R, sigma, ot, Q)
                rows.append(
                    {
                        "expiry": exp,
                        "strike": K,
                        "type": typ,
                        "bid": px * 0.999,
                        "ask": px * 1.001,
                        "last": 0.0,
                    }
                )
    return rows


def test_noise_free_chain_is_clean_and_recovers_vol():
    res = build_surface(_clean_chain(), S, R, Q, AS_OF)
    assert res["summary"]["status"] == "CLEAN"
    assert res["checks"]["put_call_parity"]["violation_count"] == 0
    for e in res["expiries"]:
        assert e["n_used"] == 5


def test_implied_vol_round_trip():
    T = 0.5
    px = shared_bsm_price(S, 105.0, T, R, 0.23, OptionType.CALL, Q)
    iv, _, status = _solve_quote_iv(px, S, 105.0, T, R, Q, True)
    assert status == "ok"
    assert abs(iv - 0.23) < 1e-6


def test_surface_iv_matches_shared_solver():
    # The diagnostic must use the one shared IV solver: same root within 1e-6 on every quote.
    rows = _clean_chain()
    res = build_surface(rows, S, R, Q, AS_OF)
    checked = 0
    for q in res["quotes"]:
        if q["iv_status"] != "ok":
            continue
        ot = OptionType.CALL if q["type"] == "call" else OptionType.PUT
        ref = solve_implied_vol(
            q["mid"],
            lambda v, k=q["strike"], t=q["T"], o=ot: shared_bsm_price(S, k, t, R, v, o, Q),
        )
        assert q["iv"] == pytest.approx(ref, abs=1e-6)
        checked += 1
    assert checked == len(rows)


def test_statuses_for_out_of_bounds_prices():
    T = 0.5
    assert _solve_quote_iv(0.0, S, 105.0, T, R, Q, True)[2] == "below_intrinsic"
    assert _solve_quote_iv(S * 2, S, 105.0, T, R, Q, True)[2] == "above_upper_bound"
    assert _solve_quote_iv(95.0, S, 105.0, T, R, Q, True)[2] == "above_vol_cap"


def test_missing_price_is_flagged_and_not_used():
    rows = _clean_chain()
    rows.append(
        {
            "expiry": AS_OF + dt.timedelta(days=30),
            "strike": 110.0,
            "type": "call",
            "bid": 0.0,
            "ask": 0.0,
            "last": 0.0,
        }
    )
    res = build_surface(rows, S, R, Q, AS_OF)
    bad = [q for q in res["quotes"] if q["iv_status"] == "no_price"]
    assert len(bad) == 1
    assert bad[0]["used_in_surface"] is False
    assert "no_price" in bad[0]["flags"]
    assert res["summary"]["flag_counts"]["no_price"] == 1


def test_parity_violation_is_detected():
    rows = _clean_chain()
    for row in rows:
        if (
            row["type"] == "put"
            and row["strike"] == 100.0
            and row["expiry"] == AS_OF + dt.timedelta(days=30)
        ):
            row["bid"] += 1.0
            row["ask"] += 1.0
    res = build_surface(rows, S, R, Q, AS_OF)
    assert res["checks"]["put_call_parity"]["violation_count"] >= 1
    assert res["summary"]["status"] == "FLAGS"


def test_nan_quote_fields_produce_strict_json():
    rows = _clean_chain()
    rows.append(
        {
            "expiry": AS_OF + dt.timedelta(days=30),
            "strike": 97.0,
            "type": "put",
            "bid": float("nan"),
            "ask": float("nan"),
            "last": float("nan"),
        }
    )
    res = build_surface(rows, S, R, Q, AS_OF)
    json.dumps(res, allow_nan=False)  # raises if any NaN or inf is left
