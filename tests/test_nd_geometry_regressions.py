"""Regression tests for nd_geometry defects (issues #11, #7)."""

import numpy as np

import nd_geometry.probability as probability
from nd_geometry.model import Input, Model, Output
from nd_geometry.probability import RiskEvent, quantile_profile


def _toy_model() -> Model:
    return Model(
        name="toy",
        inputs=(
            Input("a", "x", 0.0, 1.0, 0.5),
            Input("b", "x", 0.0, 1.0, 0.5),
            Input("c", "x", 0.0, 1.0, 0.5),
        ),
        outputs=(Output("y1", "x"), Output("y2", "x")),
        function=lambda v: {"y1": v["a"] + v["b"] + v["c"], "y2": v["a"] - v["c"]},
    )


def _record_correlations(monkeypatch):
    seen = []
    real = probability.monte_carlo

    def spy(model, events, **kwargs):
        seen.append((tuple(e.input_name for e in events), kwargs.get("correlation")))
        return real(model, events, **kwargs)

    monkeypatch.setattr(probability, "monte_carlo", spy)
    return seen


def test_quantile_profile_passes_documented_submatrix(monkeypatch):
    # Issue #11: a-c = 0.8, b-c = 0.5, a-b = 0 (positive definite). Events in order (a, b, c).
    corr = np.array([[1.0, 0.0, 0.8], [0.0, 1.0, 0.5], [0.8, 0.5, 1.0]])
    events = (
        RiskEvent("a", 0.2, 0.1, 0.5),
        RiskEvent("b", 0.2, 0.1, 0.5),
        RiskEvent("c", 0.2, 0.1, 0.5),
    )
    seen = _record_correlations(monkeypatch)
    quantile_profile(_toy_model(), events, "a", "y1", points=2, draws=50, correlation=corr, seed=1)
    quantile_profile(_toy_model(), events, "b", "y1", points=2, draws=50, correlation=corr, seed=1)

    vary_a = [m for names, m in seen if names == ("b", "c")][0]
    vary_b = [m for names, m in seen if names == ("a", "c")][0]
    np.testing.assert_allclose(vary_a, [[1.0, 0.5], [0.5, 1.0]])
    np.testing.assert_allclose(vary_b, [[1.0, 0.8], [0.8, 1.0]])
