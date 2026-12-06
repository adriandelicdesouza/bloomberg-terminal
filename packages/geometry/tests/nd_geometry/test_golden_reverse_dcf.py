"""Golden values for the reverse DCF on a toy linear model with a closed-form answer
(assessment #7).

price = 10 x + 5 y on x, y in [0, 10], base (5, 2), so the base price is 60. The second output x + y
exists only because a model needs two outputs. With uniform beliefs on both inputs,
P(price >= 60) = P(2x + y >= 12) = 0.65 exactly (integral over the unit square, worked by hand).
"""

import pytest

from nd_geometry.density import Belief, belief_density
from nd_geometry.model import Input, Model, Output
from nd_geometry.reverse import reverse_dcf, solve_driver


def _toy_model() -> Model:
    def function(v):
        return {"implied_price": 10 * v["x"] + 5 * v["y"], "other": v["x"] + v["y"]}

    return Model(
        name="toy",
        inputs=(Input("x", "x", 0.0, 10.0, 5.0), Input("y", "x", 0.0, 10.0, 2.0)),
        outputs=(Output("implied_price", "$"), Output("other", "$")),
        function=function,
    )


@pytest.fixture(scope="module")
def beliefs_result():
    model = _toy_model()
    beliefs = {"x": Belief("uniform"), "y": Belief("uniform")}
    return belief_density(model, beliefs, draws=40_000, seed=1)


def test_solve_driver_recovers_the_closed_form_root():
    # At y = 2: 10 x + 10 = 100 gives x = 9.
    solve = solve_driver(_toy_model(), "x", 100.0, "implied_price")
    assert solve.status == "solved"
    assert solve.value == pytest.approx(9.0, abs=1e-9)


def test_solve_driver_with_another_point_held_fixed():
    # With x held at 5: 50 + 5 y = 60 gives y = 2.
    solve = solve_driver(_toy_model(), "y", 60.0, "implied_price", at={"x": 5.0, "y": 2.0})
    assert solve.value == pytest.approx(2.0, abs=1e-9)


def test_solve_driver_reports_targets_beyond_the_driver_range():
    above = solve_driver(_toy_model(), "x", 1000.0, "implied_price")
    below = solve_driver(_toy_model(), "x", -5.0, "implied_price")
    assert above.value is None and above.status == "unreachable: needs more than high"
    assert below.value is None and below.status == "unreachable: needs less than low"


def test_feasible_interval_is_the_corner_range():
    # Corners of the box give prices 0 (x=0, y=0) and 150 (x=10, y=10).
    result = reverse_dcf(beliefs_result_for_interval(), market_price=60.0)
    assert result.feasible_interval == pytest.approx((0.0, 150.0), abs=1e-9)
    assert result.attainable is True
    assert reverse_dcf(beliefs_result_for_interval(), market_price=200.0).attainable is False


def beliefs_result_for_interval():
    return belief_density(
        _toy_model(), {"x": Belief("uniform"), "y": Belief("uniform")}, draws=2_000, seed=2
    )


def test_belief_mass_at_the_base_price_matches_the_hand_integral(beliefs_result):
    result = reverse_dcf(beliefs_result, market_price=60.0)
    assert result.prob_at_or_above == pytest.approx(0.65, abs=0.01)


def test_percentile_and_mass_at_or_above_are_complements(beliefs_result):
    result = reverse_dcf(beliefs_result, market_price=60.0)
    assert result.belief_percentile + result.prob_at_or_above == pytest.approx(1.0, abs=1e-12)


def test_reverse_dcf_report_lines_name_the_key_quantities(beliefs_result):
    result = reverse_dcf(beliefs_result, market_price=60.0)
    text = "\n".join(result.lines())
    assert "Belief mass at or above the market price" in text
    assert "needs" in text or "unreachable" in text
