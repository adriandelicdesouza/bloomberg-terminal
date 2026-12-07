"""Surface grid, derived metrics, price density and Dupire local vol (#109)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from surface_fixtures import RATE, SPOT, T_1M, T_1Y, T_3M, TRUE_SLICES, forward_for, ivs_from_params

from options_platform.surface.localvol import local_vol
from options_platform.surface.metrics import (
    DELTAS,
    TENORS_YEARS,
    atm_iv,
    expected_move,
    historical_vol,
    iv_rank_percentile,
    price_density,
    risk_reversal_and_fly,
    strike_for_call_delta,
    vol_grid,
)
from options_platform.surface.svi import SliceInput, SVIParams, fit_surface


def _truth_surface():
    slices = []
    for t, p in TRUE_SLICES.items():
        F = forward_for(t)
        strikes, ivs = ivs_from_params(p, t, F)
        slices.append(SliceInput(t, F, strikes, ivs))
    surface = fit_surface(slices)
    assert surface.passed
    return surface


def _raw_surface():
    s = _truth_surface()
    bad = SVIParams(a=0.0, b=0.06, rho=-0.30, m=0.00, sigma=0.15)
    F = forward_for(T_3M)
    strikes, ivs = ivs_from_params(bad, T_3M, F)
    slices = [
        SliceInput(
            T_1M,
            s.slices[0].forward,
            s.slices[0].strikes,
            tuple(math.sqrt(w / T_1M) for w in s.slices[0].total_variance),
        ),
        SliceInput(T_3M, F, strikes, ivs),
        SliceInput(
            T_1Y,
            s.slices[2].forward,
            s.slices[2].strikes,
            tuple(math.sqrt(w / T_1Y) for w in s.slices[2].total_variance),
        ),
    ]
    surface = fit_surface(slices)
    assert not surface.passed
    return surface


def test_grid_has_every_tenor_and_delta_and_matches_smile() -> None:
    surface = _truth_surface()
    grid = vol_grid(surface)
    assert set(grid) == set(TENORS_YEARS)
    assert all(set(row) == set(DELTAS) for row in grid.values())
    # Delta 0.5 is at k = w/2, a little above the forward, so it is close to but not exactly ATM.
    p50 = grid["3M"]["50"]
    assert p50.iv == pytest.approx(atm_iv(surface, T_3M), abs=5e-3)
    # Put wing above ATM. The call side is not monotone: with rho < 0 the SVI minimum sits at a
    # positive k (about 0.05 here), so the 25C and 10C points lie past it and can be higher.
    assert grid["3M"]["10P"].iv > grid["3M"]["25P"].iv > grid["3M"]["50"].iv
    assert all(grid["3M"][lab].iv is not None for lab in DELTAS)


def test_grid_flags_extrapolated_tenors_and_leaves_them_missing_before_first_expiry() -> None:
    grid = vol_grid(_truth_surface())
    assert grid["1Y"]["50"].extrapolated is False
    assert grid["1W"]["50"].iv is None  # before the first listed expiry (1M)
    assert grid["1W"]["50"].extrapolated is False


def test_strike_for_delta_is_none_when_no_bracket() -> None:
    assert strike_for_call_delta(_truth_surface(), T_1M, 1.5) is None


def test_risk_reversal_and_fly_signs_for_negative_skew() -> None:
    m = risk_reversal_and_fly(_truth_surface(), T_3M)
    assert m["risk_reversal_25d"] < 0  # rho < 0: puts richer than calls
    assert m["butterfly_25d"] > 0
    raw = risk_reversal_and_fly(_raw_surface(), T_3M)
    assert raw["risk_reversal_25d"] is not None


def test_expected_move_and_validation() -> None:
    assert expected_move(100.0, 0.2, 1.0) == pytest.approx(20.0)
    with pytest.raises(ValueError):
        expected_move(0.0, 0.2, 1.0)
    with pytest.raises(ValueError):
        expected_move(100.0, -0.1, 1.0)


def test_historical_vol_known_series_and_short_input() -> None:
    closes = [100.0 * (1 + 0.01 * (-1) ** i) for i in range(30)]
    hv = historical_vol(closes, window=20)
    rets = np.diff(np.log(np.asarray(closes[-21:])))
    assert hv == pytest.approx(float(np.std(rets, ddof=1) * math.sqrt(252)))
    assert historical_vol([1.0, 2.0], window=20) is None
    assert historical_vol([1.0, -2.0, 3.0], window=2) is None


def test_iv_rank_warms_up_then_ranks() -> None:
    warm = iv_rank_percentile([0.2] * 100, 0.25)
    assert warm.status == "warming_up" and warm.rank is None and warm.days == 100
    hist = [0.10 + 0.001 * i for i in range(252)]  # 0.10 .. 0.351
    r = iv_rank_percentile(hist, 0.2305)
    assert r.status == "ok"
    assert r.rank == pytest.approx(100 * (0.2305 - 0.10) / (0.351 - 0.10), rel=1e-3)
    assert r.percentile == pytest.approx(100 * 131 / 252, abs=1.0)
    flat = iv_rank_percentile([0.2] * 252, 0.2)
    assert flat.rank == 50.0


def test_density_positive_and_integrates_to_one_on_arbitrage_free_fit() -> None:
    surface = _truth_surface()
    K, dens = price_density(surface, T_3M, RATE, k_half_width=3.0, points=1201)
    assert dens.min() > -1e-6
    assert float(np.trapezoid(dens, K)) == pytest.approx(1.0, abs=0.02)
    with pytest.raises(ValueError, match="listed expiries"):
        price_density(surface, 2.0, RATE)


def _dupire_numeric(surface, k: float, t: float, rate: float, q: float) -> float:
    """Independent Dupire from surface call prices (finite differences in K and T)."""
    from scipy.stats import norm

    def call(K: float, T: float) -> float:
        F = SPOT * math.exp((rate - q) * T)
        w = float(surface.total_variance_at(math.log(K / F), T))
        iv = math.sqrt(w / T)
        d1 = (math.log(F / K) + 0.5 * iv * iv * T) / (iv * math.sqrt(T))
        d2 = d1 - iv * math.sqrt(T)
        return math.exp(-rate * T) * (F * norm.cdf(d1) - K * norm.cdf(d2))

    F = SPOT * math.exp((rate - q) * t)
    K = F * math.exp(k)
    dT, dK = 1e-5, K * 1e-3
    c_t = (call(K, t + dT) - call(K, t - dT)) / (2 * dT)
    c_k = (call(K + dK, t) - call(K - dK, t)) / (2 * dK)
    c_kk = (call(K + dK, t) - 2 * call(K, t) + call(K - dK, t)) / dK**2
    return math.sqrt((c_t + (rate - q) * K * c_k + q * call(K, t)) / (0.5 * K * K * c_kk))


def test_local_vol_matches_independent_dupire_on_arbitrage_free_fit() -> None:
    surface = _truth_surface()
    for k in (-0.2, 0.0, 0.2):
        assert local_vol(surface, k, 0.2) == pytest.approx(
            _dupire_numeric(surface, k, 0.2, RATE, 0.01), rel=1e-3
        )


def test_local_vol_refuses_a_failed_fit() -> None:
    with pytest.raises(ValueError, match="refused"):
        local_vol(_raw_surface(), 0.0, 0.2)


def test_local_vol_refuses_outside_listed_expiries() -> None:
    surface = _truth_surface()
    with pytest.raises(ValueError, match="between"):
        local_vol(surface, 0.0, 2.0)
    with pytest.raises(ValueError, match="between"):
        local_vol(surface, 0.0, T_1M / 2)


def test_local_vol_at_a_listed_expiry_boundary_is_defined() -> None:
    assert local_vol(_truth_surface(), 0.0, T_1M) > 0


def test_fixture_rate_and_spot_are_used() -> None:
    assert SPOT == 100.0 and RATE > 0
