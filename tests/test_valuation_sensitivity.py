"""WACC x terminal growth sensitivity grid (docs/design/valuation-ux.md).

The engine is a spy: the grid calls it once per valid cell with the overridden WACC and
terminal growth, skips cells where growth is not below WACC, and maps refusals to None.
"""

from __future__ import annotations

import time
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from erp_engine.core.errors import EngineError

from app.api.valuation import runner
from app.api.valuation import sensitivity as sens
from app.api.valuation.assumptions import derive
from tests.test_valuation_inputs import MARKET, SHARES, TODAY, _years  # noqa: E402


def _assumptions():
    return derive(_years(), SHARES, MARKET, TODAY)


class _Spy:
    def __init__(self, refuse_growth_above: D | None = None):
        self.calls: list[tuple[D, D]] = []
        self.refuse_growth_above = refuse_growth_above

    def __call__(self, a, today, *, trace=True):
        self.calls.append((a.wacc, a.terminal_g))
        if (
            self.refuse_growth_above is not None
            and a.terminal_g > self.refuse_growth_above
        ):
            raise EngineError("TEST", "refused")
        return SimpleNamespace(
            per_share=SimpleNamespace(value=a.wacc * 1000 + a.terminal_g)
        )


def test_grid_is_wacc_by_growth_and_centred_on_the_base_case():
    a = _assumptions()
    spy = _Spy()
    g = sens.grid(a, TODAY, spy)
    assert len(g.wacc) == len(sens.WACC_STEPS) == 5
    assert len(g.terminal_growth) == len(sens.GROWTH_STEPS) == 5
    assert g.wacc[2] == a.wacc
    assert g.terminal_growth[2] == a.terminal_g
    assert g.base_wacc == a.wacc
    assert len(spy.calls) == 25


def test_cell_values_are_the_engine_values_unchanged():
    a = _assumptions()
    g = sens.grid(a, TODAY, _Spy())
    centre = g.cells[2][2]
    assert centre == a.wacc * 1000 + a.terminal_g
    assert isinstance(centre, D)


def test_growth_at_or_above_wacc_is_not_run_and_is_none():
    a = _assumptions()
    spy = _Spy()
    # A WACC step that puts wacc at or below a growth step must not reach the engine.
    g = sens.grid(a, TODAY, spy, wacc_steps=(D("-1"), D("0")), growth_steps=(D("0"),))
    assert g.cells[0][0] is None
    assert len(spy.calls) == 1


def test_engine_refusal_maps_to_none_and_the_rest_still_compute():
    a = _assumptions()
    spy = _Spy(refuse_growth_above=a.terminal_g - D("0.0001"))
    g = sens.grid(a, TODAY, spy)
    assert g.cells[2][2] is None
    assert g.cells[2][0] is not None


def test_grid_refuses_to_exceed_the_cell_cap():
    a = _assumptions()
    too_many = tuple(D(i) / 10000 for i in range(8))
    with pytest.raises(ValueError):
        sens.grid(a, TODAY, _Spy(), wacc_steps=too_many, growth_steps=too_many)


def test_real_engine_grid_responds_under_two_seconds():
    """Real engine, no spy: the 25-cell grid must answer in under 2 s."""
    a = _assumptions()
    start = time.perf_counter()
    g = sens.grid(a, TODAY, runner.run)
    elapsed = time.perf_counter() - start
    assert elapsed < 2.0, f"25-cell grid took {elapsed:.2f}s"
    assert g.cells[2][2] is not None
