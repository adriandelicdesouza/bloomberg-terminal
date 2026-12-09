"""The valuation boundary between nd_geometry and erp_engine (D8: one valuation engine).

nd_geometry draws model inputs (margins, rates, WACC, growth) and needs a per-share value for each
draw. It never does DCF arithmetic itself: a `Valuator` maps a draw onto `erp_engine` inputs, runs
the engine with `trace=False` and returns the outputs the model asks for.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Protocol

from erp_engine.api import run_valuation
from erp_engine.core.timeline import Convention
from erp_engine.inputs import (
    Bridge,
    Method,
    Operating,
    Shares,
    Terminal,
    TerminalForm,
    ValuationInputs,
    YearDrivers,
)

# The engine needs dates for its timeline, but a draw has no calendar: balance sheet and valuation
# date coincide, so the roll-forward is the identity and only the period structure matters.
_NOTIONAL_DATE = date(2000, 1, 1)


class Valuator(Protocol):
    """Values one draw. `revenues` is the revenue path, index 0 the base year."""

    def value(self, draw: Mapping[str, float], revenues: Sequence[float]) -> dict[str, float]:
        """Return `implied_price`, `enterprise_value`, `tv_share` and `exit_multiple`."""
        ...


def _d(x: float) -> Decimal:
    """A finite float as the engine's Decimal, via its shortest repr (no binary expansion)."""
    value = float(x)
    if not math.isfinite(value):
        raise ValueError(f"draw value {x!r} is not finite")
    return Decimal(repr(value))


def _at(v: Mapping[str, float], name: str, t: int, default: float | None = None) -> float:
    """Driver `name` in forecast year t: its year-specific input `<name>_y<t>` if present, else the
    single input."""
    key = f"{name}_y{t}"
    if key in v:
        return v[key]
    return v[name] if default is None else v.get(name, default)


class EngineValuator:
    """The default Valuator: draw inputs to `erp_engine` FCFF inputs, valued with `trace=False`.

    Mapping (exact for a constant NWC ratio; see the notes on each line):
    - growth: the revenue path's year-on-year ratios;
    - capex: capex_pct plus other_reinvest_pct (both are cash out as a share of revenue);
    - NWC: the engine's NWC balance is nwc_pct x revenue, so nwc_0 = nwc_pct_1 x revenue_0 gives the
      first-year change exactly; later years differ from the old increment-based form only when
      nwc_pct varies by year;
    - terminal value: SIMPLE Gordon growth at terminal_growth on the final-year FCFF;
    - WACC: one discount rate for every period; mid-period timing unless mid_year is False;
    - net debt: split into the bridge's cash and debt, so equity = EV - net_debt.
    """

    def __init__(self, *, shares: float, net_debt: float, mid_year: bool = True) -> None:
        self.shares = shares
        self.net_debt = net_debt
        self.convention = Convention.MID_PERIOD if mid_year else Convention.END_OF_PERIOD
        self._bridge = Bridge(
            cash=_d(max(-net_debt, 0.0)),
            debt=_d(max(net_debt, 0.0)),
        )
        self._shares = Shares(basic=_d(shares), base_date=_NOTIONAL_DATE)

    def inputs(
        self, draw: Mapping[str, float], revenues: Sequence[float]
    ) -> tuple[ValuationInputs, float, float]:
        """The engine inputs for one draw, with the WACC and terminal growth it used."""
        from .dcf import wacc_of

        wacc, tg = wacc_of(draw), draw["terminal_growth"]
        if wacc <= tg:
            raise ValueError("WACC must be greater than terminal growth.")
        n = len(revenues) - 1
        if n < 1:
            raise ValueError("a valuation needs at least one forecast year")
        years = tuple(
            YearDrivers(
                growth=_d(revenues[t] / revenues[t - 1] - 1.0),
                ebit_margin=_d(_at(draw, "ebit_margin", t)),
                tax_rate=_d(_at(draw, "tax_rate", t)),
                da_pct=_d(_at(draw, "da_pct", t)),
                capex_pct=_d(_at(draw, "capex_pct", t) + _at(draw, "other_reinvest_pct", t, 0.0)),
                nwc_pct=_d(_at(draw, "nwc_pct", t)),
            )
            for t in range(1, n + 1)
        )
        operating = Operating(
            revenue_0=_d(revenues[0]),
            nwc_0=_d(_at(draw, "nwc_pct", 1) * revenues[0]),
            years=years,
        )
        inputs = ValuationInputs(
            method=Method.FCFF,
            currency="USD",
            balance_sheet_date=_NOTIONAL_DATE,
            valuation_date=_NOTIONAL_DATE,
            convention=self.convention,
            operating=operating,
            terminal=Terminal(TerminalForm.SIMPLE, _d(tg)),
            shares=self._shares,
            discount_rates=(_d(wacc),),
            bridge=self._bridge,
        )
        return inputs, wacc, tg

    def value(self, draw: Mapping[str, float], revenues: Sequence[float]) -> dict[str, float]:
        inputs, _, _ = self.inputs(draw, revenues)
        result = run_valuation(inputs, trace=False)
        ev = float(result.primary.value)
        pv_tv = float(result.pv_terminal)
        tv = float(result.terminal.value)
        # Output conventions that keep the polytope finite at extreme corners of a wide box: when
        # enterprise value is not positive, all of the value is terminal and the exit multiple is 0.
        last = len(revenues) - 1
        ebitda_n = revenues[last] * (_at(draw, "ebit_margin", last) + _at(draw, "da_pct", last))
        # tv_share is meaningful only when EV > 0 and the explicit-period PV (EV - PV(TV)) >= 0
        # (issue #281). Other draws keep the convention values above but are flagged.
        meaningful = ev > 0 and (ev - pv_tv) >= 0
        return {
            "implied_price": float(result.per_share.value),
            "enterprise_value": ev,
            "tv_share": pv_tv / ev if ev > 0 else 1.0,
            "exit_multiple": tv / ebitda_n if ebitda_n > 0 else 0.0,
            "tv_meaningful": 1.0 if meaningful else 0.0,
        }
