"""The Valuator adapter: erp_engine mapping, trace-off equivalence, belief median equivalence."""

from __future__ import annotations

import numpy as np
import pytest
from erp_engine.api import run_valuation
from nd_fixtures import company_stub

from nd_geometry.dcf import company_model
from nd_geometry.density import sample_beliefs
from nd_geometry.valuator import EngineValuator

REVS = [100.0, 110.0, 121.0]
DRAW = {
    "ebit_margin": 0.20,
    "tax_rate": 0.25,
    "capex_pct": 0.05,
    "da_pct": 0.04,
    "nwc_pct": 0.10,
    "other_reinvest_pct": 0.02,
    "wacc": 0.10,
    "terminal_growth": 0.02,
}


def test_other_reinvestment_is_folded_into_capex():
    v = EngineValuator(shares=10.0, net_debt=20.0)
    folded = dict(DRAW, capex_pct=0.07, other_reinvest_pct=0.0)
    assert v.value(DRAW, REVS)["implied_price"] == pytest.approx(
        v.value(folded, REVS)["implied_price"], rel=1e-12
    )


def test_adapter_builds_fcff_inputs_with_mid_period_convention():
    from erp_engine.core.timeline import Convention

    inputs, wacc, tg = EngineValuator(shares=10.0, net_debt=20.0).inputs(DRAW, REVS)
    assert inputs.convention is Convention.MID_PERIOD
    assert (wacc, tg) == (0.10, 0.02)
    assert len(inputs.operating.years) == 2
    assert str(inputs.discount_rates[0]) == "0.1"


def test_net_debt_sign_splits_into_bridge_cash_and_debt():
    up = EngineValuator(shares=10.0, net_debt=20.0).value(DRAW, REVS)["implied_price"]
    net_cash = EngineValuator(shares=10.0, net_debt=-20.0).value(DRAW, REVS)["implied_price"]
    ev = EngineValuator(shares=10.0, net_debt=0.0).value(DRAW, REVS)["enterprise_value"]
    assert up == pytest.approx((ev - 20.0) / 10.0, rel=1e-12)
    assert net_cash == pytest.approx((ev + 20.0) / 10.0, rel=1e-12)


def test_wacc_at_or_below_growth_is_refused():
    with pytest.raises(ValueError):
        EngineValuator(shares=10.0, net_debt=0.0).value(dict(DRAW, wacc=0.02), REVS)


def test_non_finite_draw_is_refused():
    with pytest.raises(ValueError, match="not finite"):
        EngineValuator(shares=10.0, net_debt=0.0).value(dict(DRAW, ebit_margin=float("nan")), REVS)


def test_output_conventions_when_value_is_not_positive():
    out = EngineValuator(shares=10.0, net_debt=1000.0).value(DRAW, REVS)
    assert out["enterprise_value"] < 0 or out["tv_share"] != 1.0
    neg = EngineValuator(shares=10.0, net_debt=0.0).value(
        dict(DRAW, ebit_margin=-0.5, da_pct=0.0), REVS
    )
    if neg["enterprise_value"] <= 0:
        assert neg["tv_share"] == 1.0 and neg["exit_multiple"] == 0.0


def test_trace_off_matches_direct_engine_run_on_the_same_inputs():
    inputs, _, _ = EngineValuator(shares=10.0, net_debt=20.0).inputs(DRAW, REVS)
    traced = run_valuation(inputs)
    lean = run_valuation(inputs, trace=False)
    assert lean.per_share.value == traced.per_share.value
    assert lean.primary.value == traced.primary.value


def test_belief_median_equals_engine_run_on_median_inputs():
    company = company_stub()
    model, build = company_model(company, years=5)
    draws = sample_beliefs(model, {}, 400, 7)
    names = model.input_names
    rows = [dict(zip(names, r, strict=False)) for r in draws]
    prices = np.array([model.evaluate(r)["implied_price"] for r in rows])
    median_inputs = {n: float(np.median([r[n] for r in rows])) for n in names}
    # Median of each input is not the median of the output (the map is nonlinear), so the
    # tolerance is a stated, deliberately loose 5% of the belief median.
    direct = EngineValuator(shares=company.shares, net_debt=company.net_debt).value(
        median_inputs, build.revenues(median_inputs)
    )["implied_price"]
    assert direct == pytest.approx(float(np.median(prices)), rel=0.05)
