"""WACC x terminal growth sensitivity grid (VAL page, docs/design/valuation-ux.md).

Each cell is one engine run with two inputs overridden. The grid is pure: the run
function is an argument, so tests can count calls. It does no arithmetic on the
per-share value. Money and rates stay Decimal.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal as D

from erp_engine.core.errors import EngineError

from app.api.valuation.assumptions import Assumptions

# Offsets from the base case as Decimal fractions. 5 x 5 keeps the response under 2 s.
WACC_STEPS: tuple[D, ...] = (D("-0.01"), D("-0.005"), D("0"), D("0.005"), D("0.01"))
GROWTH_STEPS: tuple[D, ...] = (
    D("-0.005"),
    D("-0.0025"),
    D("0"),
    D("0.0025"),
    D("0.005"),
)

MAX_CELLS = 49


@dataclass(frozen=True)
class Grid:
    wacc: tuple[D, ...]
    terminal_growth: tuple[D, ...]
    # cells[i][j]: fair value per share at wacc[i] and terminal_growth[j]; None when the
    # engine refuses the inputs.
    cells: tuple[tuple[D | None, ...], ...]
    base_wacc: D
    base_terminal_growth: D


def grid(
    a: Assumptions,
    today: dt.date,
    run: Callable[..., object],
    *,
    wacc_steps: tuple[D, ...] = WACC_STEPS,
    growth_steps: tuple[D, ...] = GROWTH_STEPS,
) -> Grid:
    """Fair value per share over the WACC and terminal-growth offsets around ``a``."""
    if len(wacc_steps) * len(growth_steps) > MAX_CELLS:
        raise ValueError("sensitivity grid is larger than MAX_CELLS")
    waccs = tuple(a.wacc + s for s in wacc_steps)
    gs = tuple(a.terminal_g + s for s in growth_steps)
    rows: list[tuple[D | None, ...]] = []
    for w in waccs:
        row: list[D | None] = []
        for g in gs:
            # Terminal growth at or above WACC is not a valid Gordon-style value.
            if g >= w:
                row.append(None)
                continue
            try:
                res = run(a.with_overrides(wacc=w, terminal_g=g), today, trace=False)
            except EngineError:
                row.append(None)
                continue
            row.append(res.per_share.value)  # type: ignore[attr-defined]
        rows.append(tuple(row))
    return Grid(waccs, gs, tuple(rows), a.wacc, a.terminal_g)
