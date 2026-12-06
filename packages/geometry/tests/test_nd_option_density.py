"""Option-implied price density: golden recovery and diagnostics (issues #1, #2, #7)."""

import math

import numpy as np
import pytest
from scipy.stats import lognorm

from nd_geometry.option_combine import _bsm_call, option_density, otm_call_quotes

S, R, T, VOL = 100.0, 0.04, 0.5, 0.22
FORWARD = S * math.exp(R * T)
STRIKES = np.arange(60.0, 151.0, 5.0)


def _chain(vol_at_strike):
    """Put-call-parity-consistent quotes for a smile given as vol_at_strike(K)."""
    quotes = []
    for k in STRIKES:
        k = float(k)
        vol = vol_at_strike(k)
        call = _bsm_call(S, k, T, R, vol, 0.0)
        if k >= S:
            quotes.append((k, "call", call))
        else:
            quotes.append((k, "put", call - S + k * math.exp(-R * T)))
    return otm_call_quotes(quotes, S, R, T)


def _curved(c):
    return lambda k: VOL - 0.10 * math.log(k / FORWARD) + c * math.log(k / FORWARD) ** 2


def test_flat_vol_recovers_lognormal_density():
    strikes, calls = _chain(lambda k: VOL)
    opt = option_density(strikes, calls, S, R, T)
    mu = math.log(FORWARD) - 0.5 * VOL * VOL * T
    sd = VOL * math.sqrt(T)
    truth = np.exp(-((np.log(opt.grid) - mu) ** 2) / (2 * sd * sd)) / (
        opt.grid * sd * math.sqrt(2 * math.pi)
    )
    assert np.trapezoid(np.abs(opt.density - truth), opt.grid) < 1e-3
    for p in (0.05, 0.5, 0.95):
        assert opt.quantiles((p,))[p] == pytest.approx(
            lognorm.ppf(p, sd, scale=math.exp(mu)), rel=1e-3
        )


def test_flat_vol_has_clean_diagnostics():
    strikes, calls = _chain(lambda k: VOL)
    opt = option_density(strikes, calls, S, R, T)
    assert opt.raw_mass == pytest.approx(1.0, abs=1e-3)
    assert opt.negative_mass_share < 1e-6
    assert abs(opt.mean_forward_error) < 1e-4
    assert opt.warnings == ()


def test_strong_curvature_is_flagged_not_silently_normalised():
    # Issue #1, c=0.8: raw mass 1.232 and mean/forward 0.922 in the report.
    strikes, calls = _chain(_curved(0.8))
    opt = option_density(strikes, calls, S, R, T)
    assert opt.raw_mass > 1 + 0.01
    assert any("raw mass" in w for w in opt.warnings)
    assert any("forward" in w for w in opt.warnings)


def test_mean_error_and_raw_mass_are_reported_numbers():
    strikes, calls = _chain(_curved(0.6))
    opt = option_density(strikes, calls, S, R, T)
    assert opt.raw_mass == pytest.approx(1.116, abs=0.01)
    # The lower wing is over the 5% cap, so the returned density is cut back to the quoted strikes
    # before the mean is taken. The pre-cap mean/forward was 0.949; the returned density now gives
    # 1.008 (issue #2).
    assert opt.capped_wings == ("lower",)
    assert opt.mean_forward_error == pytest.approx(1.008 - 1, abs=0.002)


def test_mass_outside_quotes_matches_integral_of_returned_density():
    # Issue #2: extrapolated mass must equal the trapezoid integral of the returned density.
    strikes, calls = _chain(_curved(0.4))
    opt = option_density(strikes, calls, S, R, T)
    below = np.trapezoid(np.where(opt.grid < strikes.min(), opt.density, 0.0), opt.grid)
    above = np.trapezoid(np.where(opt.grid > strikes.max(), opt.density, 0.0), opt.grid)
    assert opt.mass_below_quotes == pytest.approx(below, abs=2e-3)
    assert opt.mass_above_quotes == pytest.approx(above, abs=2e-3)
