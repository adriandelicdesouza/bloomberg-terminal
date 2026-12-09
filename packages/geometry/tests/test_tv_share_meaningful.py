"""tv_share is reported only for meaningful draws (issue #281, option 1)."""

import numpy as np
from nd_fixtures import company_stub

from nd_geometry.dcf import company_model
from nd_geometry.density import FLAGGED_OUTPUT, belief_density
from nd_geometry.model import Input, Model, Output


def _toy_model(flagged: bool) -> Model:
    """Two outputs; tv_share is flagged not meaningful when z < 0.5."""

    def function(v):
        x, z = v["x"], v["z"]
        result = {"implied_price": 10.0 * x + z, "tv_share": z}
        if flagged:
            result["flag_tv_share"] = 1.0 if z >= 0.5 else 0.0
        return result

    return Model(
        name="toy",
        inputs=(Input("x", "frac", 0.0, 1.0, 0.5), Input("z", "frac", 0.0, 1.0, 0.5)),
        outputs=(Output("implied_price", "$"), Output("tv_share", "%")),
        function=function,
    )


def test_tv_share_bounds_use_only_meaningful_draws():
    result = belief_density(_toy_model(True), draws=2000, seed=1)
    meaningful = result.tv_meaningful()
    values = result.column(FLAGGED_OUTPUT)
    assert 0 < result.not_meaningful_share() < 1
    assert np.isclose(result.not_meaningful_share(), 1 - meaningful.mean())
    low, high = result.support(FLAGGED_OUTPUT)
    assert low == values[meaningful].min()
    assert high == values[meaningful].max()
    assert low >= 0.5
    assert high > low
    assert result.quantiles(FLAGGED_OUTPUT)[0.5] >= 0.5


def test_models_without_flags_treat_every_draw_as_meaningful():
    result = belief_density(_toy_model(False), draws=500, seed=2)
    assert result.not_meaningful_share() == 0.0
    assert result.support(FLAGGED_OUTPUT)[0] == result.column(FLAGGED_OUTPUT).min()


def test_implied_price_bounds_are_not_changed_by_the_flag():
    flagged = belief_density(_toy_model(True), draws=500, seed=3)
    plain = belief_density(_toy_model(False), draws=500, seed=3)
    assert flagged.support("implied_price") == plain.support("implied_price")


def test_dcf_draws_carry_the_flag_and_tv_share_bounds_are_finite():
    model, _ = company_model(company_stub())
    result = belief_density(model, draws=200, seed=0)
    assert 0.0 <= result.not_meaningful_share() <= 1.0
    low, high = result.support(FLAGGED_OUTPUT)
    assert np.isfinite(low) and np.isfinite(high)
