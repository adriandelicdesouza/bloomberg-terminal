"""Global SSVI fit, arbitrage checks and raw-interp fallback (#108). Synthetic chains only."""

from __future__ import annotations

import numpy as np
import pytest
from surface_fixtures import LOG_MONEYNESS, T_1M, T_1Y, T_3M, forward_for

from options_platform.surface.ssvi import (
    fit_ssvi_surface,
    ssvi_butterfly_g,
    ssvi_total_variance,
)
from options_platform.surface.svi import SliceInput

RHO, ETA, GAMMA = -0.40, 0.90, 0.50
THETAS = {T_1M: 0.0035, T_3M: 0.0095, T_1Y: 0.030}


def _chain(thetas=THETAS, rho=RHO, eta=ETA, gamma=GAMMA, noise=0.0, seed=0):
    rng = np.random.default_rng(seed)
    out = []
    for t, th in thetas.items():
        F = forward_for(t)
        strikes = tuple(F * np.exp(k) for k in LOG_MONEYNESS)
        w = ssvi_total_variance(np.array(LOG_MONEYNESS), th, rho, eta, gamma)
        ivs = tuple(float(np.sqrt(x / t)) + noise * rng.standard_normal() for x in w)
        out.append(SliceInput(t, F, strikes, ivs))
    return out


def test_recovers_known_ssvi_parameters() -> None:
    surface = fit_ssvi_surface(_chain())
    assert surface.model == "ssvi"
    assert surface.passed
    assert surface.reasons == ()
    fit = surface.ssvi
    assert fit.rho == pytest.approx(RHO, abs=1e-4)
    assert fit.eta == pytest.approx(ETA, abs=1e-4)
    assert fit.gamma == pytest.approx(GAMMA, abs=1e-4)
    for got, t in zip(fit.thetas, THETAS, strict=True):
        assert got == pytest.approx(THETAS[t], rel=1e-4)
    for s in surface.slices:
        assert s.params is None and s.fit_rmse < 1e-6


def test_ssvi_surface_interpolates_in_time_and_is_flat_beyond_last_expiry() -> None:
    surface = fit_ssvi_surface(_chain())
    mid = 0.5 * (T_3M + T_1Y)
    lam = (mid - T_3M) / (T_1Y - T_3M)
    w_a = float(surface.total_variance_at(0.1, T_3M))
    w_b = float(surface.total_variance_at(0.1, T_1Y))
    assert float(surface.total_variance_at(0.1, mid)) == pytest.approx((1 - lam) * w_a + lam * w_b)
    assert surface.is_extrapolated(2.0)


def test_butterfly_density_is_positive_for_the_truth() -> None:
    k = np.linspace(-0.6, 0.6, 401)
    g = ssvi_butterfly_g(k, THETAS[T_1Y], RHO, ETA, GAMMA)
    assert np.min(g) >= 0


def test_calendar_arbitrage_chain_is_rejected_to_raw_interp() -> None:
    # The 3M slice has less ATM total variance than the 1M slice: total variance falls with time.
    bad = dict(THETAS)
    bad[T_3M] = 0.001
    surface = fit_ssvi_surface(_chain(thetas=bad))
    assert surface.model == "raw_interp"
    assert not surface.passed
    assert surface.ssvi is None
    assert any("calendar arbitrage" in r for r in surface.reasons)


def test_butterfly_arbitrage_chain_is_rejected_to_raw_interp() -> None:
    # Large eta and theta: phi * theta (1 + |rho|) is far above the density bound.
    surface = fit_ssvi_surface(_chain(thetas={T_1Y: 2.0}, eta=8.0, gamma=0.0))
    assert surface.model == "raw_interp"
    assert any("butterfly" in r or "fit" in r for r in surface.reasons)


def test_noisy_chain_falls_back_to_raw_interp_with_reasons() -> None:
    surface = fit_ssvi_surface(_chain(noise=0.08, seed=1))
    assert surface.model == "raw_interp"
    assert any("RMSE" in r for r in surface.reasons)


def test_raw_fallback_reproduces_observed_quotes() -> None:
    chain = _chain(noise=0.08, seed=1)
    surface = fit_ssvi_surface(chain)
    s = surface.slices[1]
    k_obs, w_obs = s.log_moneyness[5], s.total_variance[5]
    assert float(surface.total_variance_at(k_obs, s.expiry_years)) == pytest.approx(w_obs, rel=1e-9)


def test_input_validation_matches_svi() -> None:
    with pytest.raises(ValueError, match="no expiries"):
        fit_ssvi_surface([])
