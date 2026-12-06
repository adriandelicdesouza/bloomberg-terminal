"""input_overrides (ported from nd-polytope-visualizer phase-29, 170f700)."""

import pytest
from nd_fixtures import company_stub

from nd_geometry.dcf import company_model


def test_input_overrides_reach_wacc_parts_and_per_year_inputs():
    model, _ = company_model(
        company_stub(),
        years=5,
        wacc_build=True,
        per_year=True,
        input_overrides={"rf": (0.02, 0.03, 0.04), "ebit_margin_y2": (0.1, 0.15, 0.3)},
    )
    by = {i.name: i for i in model.inputs}
    assert (by["rf"].low, by["rf"].base, by["rf"].high) == (0.02, 0.03, 0.04)
    assert (by["ebit_margin_y2"].low, by["ebit_margin_y2"].base, by["ebit_margin_y2"].high) == (
        0.1,
        0.15,
        0.3,
    )
    # Other years keep the filings-based range and base.
    assert (by["ebit_margin_y3"].low, by["ebit_margin_y3"].base, by["ebit_margin_y3"].high) == (
        0.1,
        0.2,
        0.3,
    )


def test_unknown_override_name_is_rejected():
    with pytest.raises(ValueError, match="unknown inputs"):
        company_model(company_stub(), input_overrides={"nope": (0, 1, 2)})


def test_override_must_be_ordered_low_base_high():
    with pytest.raises(ValueError, match="low <= base <= high"):
        company_model(company_stub(), input_overrides={"wacc": (0.1, 0.05, 0.12)})
