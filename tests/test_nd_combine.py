"""Combining the DCF belief density with the option density: overlap handling (issue #13)."""

import numpy as np

from nd_geometry.option_combine import OVERLAP_REFUSE, OVERLAP_WARN, OptionDensity, combine


def _option_on(grid, centre, width):
    density = np.exp(-0.5 * ((grid - centre) / width) ** 2)
    density /= np.trapezoid(density, grid)
    return OptionDensity(
        grid,
        density,
        forward=centre,
        rate=0.0,
        q=0.0,
        t=1.0,
        fit_rmse_vol=0.0,
        points=10,
        raw_mass=1.0,
        negative_mass_share=0.0,
        mean_forward_error=0.0,
        mass_below_quotes=0.0,
        mass_above_quotes=0.0,
    )


def test_overlapping_densities_give_a_product_without_warning():
    grid = np.linspace(1, 300, 3000)
    opt = _option_on(grid, 100.0, 10.0)
    rng = np.random.default_rng(0)
    draws = rng.normal(100.0, 10.0, 4000)
    out = combine(draws, opt, market_price=100.0, points=800)
    assert out.product is not None
    assert out.overlap_coefficient > OVERLAP_WARN
    assert out.overlap_warning is None


def test_disjoint_densities_give_no_product():
    grid = np.linspace(1, 600, 4000)
    opt = _option_on(grid, 500.0, 5.0)
    rng = np.random.default_rng(1)
    draws = rng.normal(50.0, 2.0, 4000)
    out = combine(draws, opt, market_price=50.0, points=800)
    assert out.product is None
    assert out.overlap_coefficient < OVERLAP_REFUSE
    assert out.overlap_warning is not None


def test_thin_overlap_is_flagged():
    grid = np.linspace(1, 400, 4000)
    opt = _option_on(grid, 100.0, 5.0)
    rng = np.random.default_rng(2)
    # A gap of 19 between the means (option spread 5, draw spread 6) gives a coefficient near 0.05.
    draws = rng.normal(119.0, 6.0, 4000)
    out = combine(draws, opt, market_price=100.0, points=800)
    assert OVERLAP_REFUSE < out.overlap_coefficient < OVERLAP_WARN
    assert out.product is not None
    assert "thin overlap" in (out.overlap_warning or "")
