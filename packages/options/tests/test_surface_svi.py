"""SVI fit, arbitrage checks and raw-interp fallback (#108). Synthetic chains only."""

from __future__ import annotations

import numpy as np
import pytest
from surface_fixtures import (
    LOG_MONEYNESS,
    T_1M,
    T_1Y,
    T_3M,
    TRUE_SLICES,
    forward_for,
    ivs_from_params,
)

from options_platform.surface.svi import (
    SliceInput,
    SVIParams,
    butterfly_violation,
    fit_surface,
    fit_svi_slice,
)

PARAM_TOL = 2e-3


def _slices_from_truth(**overrides):
    out = []
    for t, p in TRUE_SLICES.items():
        F = forward_for(t)
        strikes, ivs = ivs_from_params(p, t, F)
        out.append(SliceInput(expiry_years=t, forward=F, strikes=strikes, ivs=ivs))
    return out


def test_recovers_known_svi_params_per_slice() -> None:
    for t, truth in TRUE_SLICES.items():
        F = forward_for(t)
        strikes, ivs = ivs_from_params(truth, t, F)
        k = np.log(np.array(strikes) / F)
        w = np.array(ivs) ** 2 * t
        params, rmse = fit_svi_slice(k, w)
        assert rmse < 1e-6
        for name in ("a", "b", "rho", "m", "sigma"):
            assert getattr(params, name) == pytest.approx(getattr(truth, name), abs=PARAM_TOL), name


def test_clean_synthetic_chain_passes_and_is_svi() -> None:
    surface = fit_surface(_slices_from_truth())
    assert surface.model == "svi"
    assert surface.passed
    assert surface.reasons == ()
    assert surface.expiries == (T_1M, T_3M, T_1Y)
    for s, t in zip(surface.slices, TRUE_SLICES, strict=True):
        assert s.params is not None and s.fit_rmse < 1e-6
        assert s.params.a == pytest.approx(TRUE_SLICES[t].a, abs=PARAM_TOL)


def test_calendar_arbitrage_chain_is_rejected_to_raw_interp() -> None:
    # The 3M slice is given less total variance than the 1M slice at every strike.
    slices = _slices_from_truth()
    bad = SVIParams(a=0.0, b=0.06, rho=-0.30, m=0.00, sigma=0.15)
    F = forward_for(T_3M)
    strikes, ivs = ivs_from_params(bad, T_3M, F)
    slices[1] = SliceInput(expiry_years=T_3M, forward=F, strikes=strikes, ivs=ivs)
    surface = fit_surface(slices)
    assert surface.model == "raw_interp"
    assert not surface.passed
    assert any("calendar arbitrage" in r for r in surface.reasons)


def test_butterfly_arbitrage_chain_is_rejected_to_raw_interp() -> None:
    # Large b with tiny sigma: the density goes negative near the kink at m.
    arb = SVIParams(a=0.0, b=2.0, rho=0.0, m=0.0, sigma=0.01)
    assert butterfly_violation(arb, np.linspace(-0.4, 0.4, 401)) is not None
    F = forward_for(T_1Y)
    strikes, ivs = ivs_from_params(arb, T_1Y, F)
    surface = fit_surface([SliceInput(T_1Y, F, strikes, ivs)])
    assert surface.model == "raw_interp"
    assert any("butterfly" in r or "fit" in r for r in surface.reasons)


def test_good_slice_has_no_butterfly() -> None:
    assert butterfly_violation(TRUE_SLICES[T_1Y], np.linspace(-0.4, 0.4, 401)) is None


def test_fit_failure_falls_back_to_raw_interp_with_reason() -> None:
    F = forward_for(T_1M)
    # Noise too large for the RMSE bound: the slice is recorded as failed, the surface is raw.
    rng = np.random.default_rng(0)
    strikes, ivs = ivs_from_params(TRUE_SLICES[T_1M], T_1M, F)
    noisy = tuple(float(v + 0.08 * rng.standard_normal()) for v in ivs)
    surface = fit_surface([SliceInput(T_1M, F, strikes, noisy)])
    assert surface.model == "raw_interp"
    assert surface.slices[0].params is None
    assert surface.slices[0].reasons


def test_too_few_points_is_a_recorded_failure_not_an_exception() -> None:
    F = forward_for(T_1M)
    strikes, ivs = ivs_from_params(TRUE_SLICES[T_1M], T_1M, F, log_m=LOG_MONEYNESS[:3])
    surface = fit_surface([SliceInput(T_1M, F, strikes, ivs)])
    assert surface.model == "raw_interp"
    assert "SVI fit failed" in surface.slices[0].reasons[0]


def test_raw_interp_surface_interpolates_observed_quotes() -> None:
    slices = _slices_from_truth()
    bad = SVIParams(a=0.0, b=0.06, rho=-0.30, m=0.00, sigma=0.15)
    F = forward_for(T_3M)
    strikes, ivs = ivs_from_params(bad, T_3M, F)
    slices[1] = SliceInput(T_3M, F, strikes, ivs)
    surface = fit_surface(slices)
    k_obs = surface.slices[1].log_moneyness[5]
    w_obs = surface.slices[1].total_variance[5]
    assert float(surface.total_variance_at(k_obs, T_3M)) == pytest.approx(w_obs, rel=1e-9)


def test_total_variance_is_linear_in_time_and_flags_extrapolation() -> None:
    surface = fit_surface(_slices_from_truth())
    mid = 0.5 * (T_3M + T_1Y)
    w_a = float(surface.total_variance_at(0.0, T_3M))
    w_b = float(surface.total_variance_at(0.0, T_1Y))
    lam = (mid - T_3M) / (T_1Y - T_3M)
    assert float(surface.total_variance_at(0.0, mid)) == pytest.approx((1 - lam) * w_a + lam * w_b)
    assert not surface.is_extrapolated(T_1Y)
    assert surface.is_extrapolated(2.0)
    # Beyond the last expiry total variance is held flat at the last slice.
    assert float(surface.total_variance_at(0.0, 2.0)) == pytest.approx(w_b)
    assert float(surface.total_variance_at(0.0, 5.0)) == pytest.approx(w_b)


def test_record_is_plain_and_complete() -> None:
    rec = fit_surface(_slices_from_truth()).to_record()
    assert rec["model"] == "svi"
    assert len(rec["slices"]) == 3
    assert set(rec["slices"][0]["params"]) == {"a", "b", "rho", "m", "sigma"}


def test_input_validation() -> None:
    with pytest.raises(ValueError, match="no expiries"):
        fit_surface([])
    F = forward_for(T_1M)
    s = SliceInput(T_1M, F, (F,) * 5, (0.2,) * 5)
    with pytest.raises(ValueError, match="duplicate"):
        fit_surface([s, s])
    with pytest.raises(ValueError, match="differ"):
        fit_surface([SliceInput(T_1M, F, (F, F), (0.2,))])
    with pytest.raises(ValueError, match="positive"):
        fit_surface([SliceInput(T_1M, 0.0, (1.0,), (0.2,))])
    with pytest.raises(ValueError, match="at least"):
        fit_svi_slice([0.0, 0.1], [0.01, 0.01])
    with pytest.raises(ValueError, match="positive and finite"):
        fit_svi_slice([0.0] * 5, [0.01, 0.01, -1.0, 0.01, 0.01])
    surface = fit_surface(_slices_from_truth())
    with pytest.raises(ValueError, match="expiry must be positive"):
        surface.total_variance_at(0.0, 0.0)
