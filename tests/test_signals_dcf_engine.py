"""The signals DCF family reads erp_engine results through geometry's belief model (#63,
D8).

Nothing in the signals path computes a DCF. These tests pin the values it reports
against direct
engine runs on the same offline company (synthetic SEC facts, no network).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

from backend import engine_api
from backend import signals_api as sa

sys.path.insert(0, str(Path(__file__).resolve().parent))

MARKET = 40.0


@pytest.fixture(scope="module")
def analysis(tmp_path_factory):
    from nd_geometry.company import analyse_company
    from synthetic_facts import make_raw

    return analyse_company(
        "SYN",
        raw=make_raw(),
        market_price=MARKET,
        draws=400,
        backtest=False,
        years=5,
        wacc_build=True,
        per_year=True,
        cache_dir=str(tmp_path_factory.mktemp("cache")),
        input_overrides={"rf": (0.03, 0.04, 0.05)},
    )


@pytest.fixture
def run_payload(analysis, monkeypatch):
    """What engine_api.run_engine returns for this company, built from the same
    analysis."""
    payload = {
        "distribution": engine_api._distribution(analysis, MARKET),
        "market_price": MARKET,
        "quality": [],
        "industry": None,
        "wacc": {},
    }
    monkeypatch.setattr(engine_api, "run_engine", lambda p, progress=None: payload)
    return payload


def test_dcf_belief_is_the_engine_sample_over_draws(analysis, run_payload):
    d = sa._dcf_one("SYN")
    assert "error" not in d
    prices = analysis.result.column("implied_price")
    # belief mean and sd are the statistics of the per-share values erp_engine gave each
    # draw
    assert d["mean"] == pytest.approx(float(np.mean(prices)), rel=1e-12)
    assert d["sd"] == pytest.approx(float(np.std(prices)), rel=1e-12)
    assert d["price"] == MARKET


def test_base_case_equals_a_direct_erp_engine_run(analysis, run_payload):
    from erp_engine.api import run_valuation
    from nd_geometry.valuator import EngineValuator

    v, revs, *_ = engine_api._base_paths(analysis)
    valuator = EngineValuator(
        shares=analysis.company.shares, net_debt=analysis.company.net_debt
    )
    inputs, _, _ = valuator.inputs(v, revs)
    direct = float(run_valuation(inputs, trace=False).per_share.value)

    d = sa._dcf_one("SYN")
    assert d["base"] == pytest.approx(direct, rel=1e-12)
    assert d["base"] == pytest.approx(run_payload["distribution"]["base_case"])


def test_signal_row_dcf_uses_engine_mean_and_sd(analysis, run_payload):
    """The valuation family's z comes from the engine belief, widened by the hand-set
    factor."""
    d = sa._dcf_one("SYN")
    prices = analysis.result.column("implied_price")
    expected_z = (float(np.mean(prices)) - MARKET) / (float(np.std(prices)) * 2.5)
    from backend import signals_engine as se

    got = se.valuation_z({"mean": d["mean"], "sd": d["sd"], "price": MARKET})
    assert got == pytest.approx(max(-3.0, min(3.0, expected_z)), rel=1e-9)
