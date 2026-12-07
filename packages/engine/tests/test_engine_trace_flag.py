"""run_valuation(trace=False) returns identical numbers to trace=True, without trace or hashes."""

from __future__ import annotations

import pytest
from engine_fixtures import load, to_inputs

from erp_engine.api import run_valuation

CASES = ["B1", "B1-VD", "B2", "B3"]


@pytest.mark.parametrize("name", CASES)
def test_trace_off_gives_identical_numbers(name: str) -> None:
    inp = to_inputs(load(name))
    full = run_valuation(inp)
    lean = run_valuation(inp, trace=False)

    assert lean.primary == full.primary
    assert lean.equity_b == full.equity_b
    assert lean.equity_v == full.equity_v
    assert lean.per_share == full.per_share
    assert lean.flows == full.flows
    assert lean.times == full.times
    assert lean.discount_factors == full.discount_factors
    assert lean.present_values == full.present_values
    assert lean.sum_pv_flows == full.sum_pv_flows
    assert lean.pv_terminal == full.pv_terminal
    assert lean.terminal == full.terminal
    assert lean.diluted_shares == full.diluted_shares
    assert lean.module_order == full.module_order
    assert lean.validation == full.validation


@pytest.mark.parametrize("name", CASES)
def test_trace_off_skips_trace_and_hashes(name: str) -> None:
    lean = run_valuation(to_inputs(load(name)), trace=False)
    assert lean.trace == {}
    assert lean.input_hash == ""
    assert lean.output_hash == ""


def test_trace_on_is_the_default() -> None:
    full = run_valuation(to_inputs(load("B1")))
    assert full.trace and full.input_hash and full.output_hash
