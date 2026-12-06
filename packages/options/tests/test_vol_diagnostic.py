import datetime as dt
import json
import math

from options_platform.analytics.vol_diagnostic import bsm_price, build_surface, implied_vol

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
                px = bsm_price(S, K, T, R, Q, sigma, typ == "call")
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
    px = bsm_price(S, 105.0, T, R, Q, 0.23, True)
    iv, _, status = implied_vol(px, S, 105.0, T, R, Q, True)
    assert status == "ok"
    assert abs(iv - 0.23) < 1e-6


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
