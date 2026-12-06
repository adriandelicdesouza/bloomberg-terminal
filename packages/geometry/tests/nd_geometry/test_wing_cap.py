"""Wing extrapolation disclosure and cap (issue #2, roadmap item 6).

A wing is the mass of the fitted density beyond the lowest or highest usable quoted strike. It is
model extrapolation, so it is reported on every density. A wing above WING_MASS_CAP is cut back to
the quoted
strikes and its mass is reported as removed, rather than extrapolated.
"""

import math

import numpy as np
import pytest
from scipy.stats import lognorm

from nd_geometry.option_combine import (
    WING_MASS_CAP,
    OptionDensity,
    _bsm_call,
    option_density,
    otm_call_quotes,
)

S, R, T, VOL = 100.0, 0.04, 0.5, 0.22
FORWARD = S * math.exp(R * T)
MU = math.log(FORWARD) - 0.5 * VOL * VOL * T
SD = VOL * math.sqrt(T)
WIDE = np.arange(60.0, 151.0, 5.0)
NARROW = np.arange(90.0, 111.0, 5.0)


def _flat_chain(strikes, rate=R, t=T, spot=S, vol=VOL, q=0.0):
    quotes = []
    for k in strikes:
        call = _bsm_call(spot, float(k), t, rate, vol, q)
        if k >= spot:
            quotes.append((float(k), "call", call))
        else:
            quotes.append(
                (float(k), "put", call - spot * math.exp(-q * t) + k * math.exp(-rate * t))
            )
    return otm_call_quotes(quotes, spot, rate, t, q)


def test_cap_value_is_five_percent_per_wing():
    assert WING_MASS_CAP == 0.05


def test_wide_chain_reports_outside_mass_and_keeps_it_under_the_cap():
    strikes, calls = _flat_chain(WIDE)
    opt = option_density(strikes, calls, S, R, T)
    assert opt.capped_wings == ()
    assert opt.mass_removed_by_cap == 0.0
    assert opt.mass_outside_quotes == pytest.approx(opt.mass_below_quotes + opt.mass_above_quotes)
    assert opt.mass_outside_quotes == pytest.approx(
        lognorm.cdf(60.0, SD, scale=math.exp(MU)) + lognorm.sf(150.0, SD, scale=math.exp(MU)),
        abs=2e-3,
    )
    # Under the cap the extrapolated density is kept as it was: mass still sits outside the quoted
    # strikes.
    outside = (opt.grid < 60.0) | (opt.grid > 150.0)
    assert np.trapezoid(opt.density[outside], opt.grid[outside]) > 0.0
    assert not any("cap" in w for w in opt.warnings)


def test_narrow_chain_over_the_cap_is_cut_back_and_reported():
    strikes, calls = _flat_chain(NARROW)
    opt = option_density(strikes, calls, S, R, T)
    # Flat 22% vol over 90 to 110 leaves far more than 5% in each tail, so both wings are capped.
    assert opt.mass_below_quotes > WING_MASS_CAP
    assert opt.mass_above_quotes > WING_MASS_CAP
    assert opt.capped_wings == ("lower", "upper")
    # Nothing is extrapolated beyond the quoted strikes on a capped wing.
    assert np.all(opt.density[opt.grid < 90.0] == 0.0)
    assert np.all(opt.density[opt.grid > 110.0] == 0.0)
    # The density is renormalised over the quoted range and still integrates to 1.
    assert np.trapezoid(opt.density, opt.grid) == pytest.approx(1.0, abs=1e-9)
    # The removed mass is the pre-cap outside mass, and it is reported.
    assert opt.mass_removed_by_cap == pytest.approx(opt.mass_outside_quotes, abs=1e-3)
    assert opt.mass_removed_by_cap > 2 * WING_MASS_CAP
    cap_warnings = [w for w in opt.warnings if "cap" in w]
    assert len(cap_warnings) == 2
    assert any("lower wing" in w for w in cap_warnings)
    assert any("upper wing" in w for w in cap_warnings)


def test_capped_density_is_still_a_valid_probability_for_the_quoted_range():
    strikes, calls = _flat_chain(NARROW)
    opt = option_density(strikes, calls, S, R, T)
    assert np.all(opt.density >= 0.0)
    assert opt.cdf()[-1] == pytest.approx(1.0)
    # After the cut the density is the lognormal conditioned on the quoted range [90, 110].
    sf = lambda k: lognorm.sf(k, SD, scale=math.exp(MU))  # noqa: E731
    conditional = (sf(100.0) - sf(110.0)) / (sf(90.0) - sf(110.0))
    assert opt.prob_above(100.0) == pytest.approx(conditional, abs=5e-3)


def test_one_wing_over_the_cap_caps_only_that_wing():
    # Drop the top strikes: the upper tail then lies beyond the quotes and exceeds the cap, while
    # the lower
    # wing stays inside it because the lower quotes reach far enough down.
    strikes, calls = _flat_chain(np.arange(60.0, 111.0, 5.0))
    opt = option_density(strikes, calls, S, R, T)
    assert opt.mass_below_quotes < WING_MASS_CAP
    assert opt.mass_above_quotes > WING_MASS_CAP
    assert opt.capped_wings == ("upper",)
    assert np.all(opt.density[opt.grid > 110.0] == 0.0)
    assert np.any(opt.density[opt.grid < 60.0] > 0.0)


def test_density_defaults_report_no_cap():
    grid = np.linspace(1.0, 3.0, 50)
    density = np.full(50, 1.0 / 2.0)
    opt = OptionDensity(
        grid,
        density,
        forward=2.0,
        rate=0.0,
        q=0.0,
        t=1.0,
        fit_rmse_vol=0.0,
        points=5,
        raw_mass=1.0,
        negative_mass_share=0.0,
        mean_forward_error=0.0,
        mass_below_quotes=0.0,
        mass_above_quotes=0.0,
    )
    assert opt.mass_outside_quotes == 0.0
    assert opt.capped_wings == ()
    assert opt.mass_removed_by_cap == 0.0
