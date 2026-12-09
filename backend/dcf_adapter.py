"""Classic DCF page -> erp_engine (#62, D8).

The classic DCF page sends float percentages-as-fractions; this module maps them to
engine inputs
(Decimal, FCFF, end-of-period convention, simple Gordon terminal value with steady-state
working
capital) and returns the engine's numbers as floats for the JSON response. No DCF
arithmetic lives
here: projection, terminal value, discounting and the equity bridge all come from
erp_engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from erp_engine.api import run_valuation
from erp_engine.core.timeline import Convention
from erp_engine.core.trace import Trace
from erp_engine.core.validation import ValidationReport
from erp_engine.forecast import project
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

TERMINAL_FORM = TerminalForm.SIMPLE_STEADY_NWC


def _d(x: float) -> Decimal:
    return Decimal(repr(float(x)))


@dataclass(frozen=True)
class ClassicInputs:
    """Validated classic-DCF inputs. Rates are fractions (0.05 = 5%)."""

    last_revenue: float
    growth: list[float]
    margins: list[float]
    tax: float
    da_pct: float
    capex_pct: float
    nwc_pct: float
    terminal_growth: float
    wacc: float
    net_debt: float
    shares: float


def to_engine_inputs(
    c: ClassicInputs,
    *,
    wacc: float | None = None,
    terminal_growth: float | None = None,
    today: date | None = None,
) -> ValuationInputs:
    """Engine inputs for the page's assumptions; `wacc`/`terminal_growth` override for
    sensitivity cells."""
    today = today or date.today()
    tax, da, cx, nwc = _d(c.tax), _d(c.da_pct), _d(c.capex_pct), _d(c.nwc_pct)
    years = tuple(
        YearDrivers(_d(g), _d(m), tax, da, cx, nwc)
        for g, m in zip(c.growth, c.margins, strict=False)
    )
    revenue_0 = _d(c.last_revenue)
    net_debt = c.net_debt
    return ValuationInputs(
        method=Method.FCFF,
        currency="USD",
        balance_sheet_date=today,
        valuation_date=today,
        convention=Convention.END_OF_PERIOD,
        # Opening NWC at the same share of revenue, so year 1's change is nwc% x the
        # revenue increase.
        operating=Operating(revenue_0=revenue_0, nwc_0=revenue_0 * nwc, years=years),
        terminal=Terminal(
            TERMINAL_FORM,
            _d(c.terminal_growth if terminal_growth is None else terminal_growth),
        ),
        shares=Shares(_d(c.shares), today),
        discount_rates=(_d(c.wacc if wacc is None else wacc),),
        bridge=Bridge(debt=_d(max(net_debt, 0.0)), cash=_d(max(-net_debt, 0.0))),
    )


def value(
    c: ClassicInputs, *, wacc: float | None = None, terminal_growth: float | None = None
) -> dict:
    """Run the engine; floats for the response plus the engine version and input
    hash."""
    inp = to_engine_inputs(c, wacc=wacc, terminal_growth=terminal_growth)
    res = run_valuation(inp)
    # Same projection the engine ran, re-run only to read revenue and NOPAT for the
    # table.
    forecast = project(inp.operating, inp.leases, ValidationReport(), Trace())
    return {
        "per_share": float(res.per_share.value),
        "enterprise_value": float(res.primary.value),
        "equity_value": float(res.equity_v.value),
        "pv_fcfs": [float(pv) for pv in res.present_values],
        "pv_explicit": float(res.sum_pv_flows),
        "pv_terminal": float(res.pv_terminal),
        "terminal_value": float(res.terminal.value),
        "terminal_fcf": float(res.terminal.terminal_flow)
        if res.terminal.terminal_flow is not None
        else None,
        "fcfs": [float(f) for f in res.flows],
        "revenues": [float(y.revenue) for y in forecast],
        "nopats": [float(y.nopat) for y in forecast],
        "engine_version": res.engine_version,
        "input_hash": res.input_hash,
        "terminal_form": TERMINAL_FORM.value,
        "convention": inp.convention.value,
        "validation": [
            {"code": c.code, "severity": c.severity.value, "message": c.message}
            for c in res.validation.checks
        ],
    }
