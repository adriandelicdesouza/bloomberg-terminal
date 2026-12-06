"""Steady-state working-capital terminal value (#62)."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal as D

import pytest
from engine_fixtures import load, to_inputs

from erp_engine.api import run_valuation
from erp_engine.core.errors import EngineError
from erp_engine.core.timeline import Convention
from erp_engine.core.validation import ValidationReport
from erp_engine.dcf.terminal import terminal_value
from erp_engine.inputs import ExitMetric, Terminal, TerminalForm


def _tv(form: TerminalForm, **nwc):
    return terminal_value(
        Terminal(form, D("0.02")),
        final_flow=D("80"),  # pre-WC flow 100 minus ΔNWC 20
        final_income=D("90"),
        final_metric={ExitMetric.EBITDA: D("150")},
        rate=D("0.10"),
        end_time=D("5"),
        convention=Convention.END_OF_PERIOD,
        is_equity=False,
        run_lease_basis=None,
        risk_free_rate=None,
        report=ValidationReport(),
        **nwc,
    )


def test_terminal_flow_is_pre_wc_flow_grown_less_nwc_growth():
    r = _tv(TerminalForm.SIMPLE_STEADY_NWC, final_nwc=D("200"), final_delta_nwc=D("20"))
    # (80 + 20) * 1.02 - 200 * 0.02 = 102 - 4 = 98
    assert r.terminal_flow == D("98")
    assert r.value == D("98") / D("0.08")


def test_simple_form_carries_final_year_nwc_change():
    r = _tv(TerminalForm.SIMPLE, final_nwc=D("200"), final_delta_nwc=D("20"))
    assert r.terminal_flow == D("80") * D("1.02")


def test_steady_nwc_needs_nwc_inputs():
    with pytest.raises(EngineError):
        _tv(TerminalForm.SIMPLE_STEADY_NWC)


def test_full_run_matches_simple_when_final_growth_equals_g():
    """When year N already grows at g, both forms give the same value."""
    inp = to_inputs(load("B1"))
    g = inp.terminal.g
    years = tuple(replace(y, growth=g) for y in inp.operating.years)
    nwc_0 = inp.operating.revenue_0 * years[0].nwc_pct
    inp = replace(inp, operating=replace(inp.operating, years=years, nwc_0=nwc_0))
    simple = run_valuation(replace(inp, terminal=Terminal(TerminalForm.SIMPLE, g)))
    steady = run_valuation(replace(inp, terminal=Terminal(TerminalForm.SIMPLE_STEADY_NWC, g)))
    assert steady.per_share.value == pytest.approx(simple.per_share.value, rel=D("1e-20"))
