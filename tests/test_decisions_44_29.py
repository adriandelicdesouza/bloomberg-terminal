"""Explicit contract multiplier (#44) and no product from an invalid option density (#29)."""

import numpy as np
import pytest

from options_platform.strategies import dollar_profit, long_call, profit


def test_dollar_profit_scales_by_multiplier():
    legs = long_call(100.0, premium=2.0)
    prices = np.array([90.0, 100.0, 110.0])
    assert dollar_profit(legs, prices, 100) == pytest.approx(profit(legs, prices) * 100)


@pytest.mark.parametrize("bad", [0, -100, 2.5, True])
def test_dollar_profit_rejects_bad_multiplier(bad):
    with pytest.raises(ValueError):
        dollar_profit(long_call(100.0), [100.0], bad)


def test_combine_gives_no_product_for_an_invalid_option_density():
    from nd_geometry.option_combine import combine

    grid = np.linspace(50, 150, 400)
    dens = np.exp(-0.5 * ((grid - 100) / 10) ** 2)
    dens /= np.trapezoid(dens, grid)

    class Opt:
        rate, q, t = 0.04, 0.0, 0.25
        valid = False
        invalid_reasons = ("negative mass",)

    Opt.grid, Opt.density = grid, dens
    draws = np.random.default_rng(0).normal(100, 10, 2000)
    out = combine(draws, Opt, 100.0)
    assert out.product is None and out.option_valid is False
    assert "invalid" in out.overlap_warning
