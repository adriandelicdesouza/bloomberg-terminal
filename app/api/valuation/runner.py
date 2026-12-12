"""Engine runs, belief draws, audit rows and signals. No DCF arithmetic lives here.

Every valuation goes through ``erp_engine.run_valuation``. Belief draws are scenario
draws: independent normal perturbations of the main drivers, each priced by the engine.
They are not the geometry belief (no copula, no calibration, #51 is open) and the VAL
page labels them as such.
"""

from __future__ import annotations

import datetime as dt
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from erp_engine.api import ValuationResult, run_valuation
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

from app.api.valuation.assumptions import FORECAST_YEARS, Assumptions

D = Decimal
DRAWS = 1000
HIST_BINS = 40
BAND = (10, 90)  # percentiles shown
DRAW_SD = {
    "growth0": D("0.03"),
    "ebit_margin": D("0.02"),
    "wacc": D("0.01"),
    "terminal_g": D("0.005"),
}
SIGNAL_GAP = D("0.15")  # DCF family: +/-15% from price
TREND_DAYS = 200


def _d(x: float) -> D:
    return D(repr(round(x, 8)))


PATH_KEYS = ("growth", "ebit_margin", "da_pct", "capex_pct")


def default_paths(a: Assumptions) -> dict[str, tuple[D, ...]]:
    """Per-year drivers when no path is given. Growth fades from year 1 to the terminal
    rate; the other drivers are held flat."""
    g0, gt = a.growth0, a.terminal_g
    span = D(FORECAST_YEARS - 1)
    return {
        "growth": tuple(g0 + (gt - g0) * D(i) / span for i in range(FORECAST_YEARS)),
        "ebit_margin": (a.ebit_margin,) * FORECAST_YEARS,
        "da_pct": (a.da_pct,) * FORECAST_YEARS,
        "capex_pct": (a.capex_pct,) * FORECAST_YEARS,
    }


def engine_inputs(
    a: Assumptions,
    today: dt.date,
    paths: Mapping[str, Sequence[D]] | None = None,
) -> ValuationInputs:
    """Engine inputs. A path (one value per forecast year) overrides its driver."""
    base = default_paths(a)
    for key, values in (paths or {}).items():
        if key not in PATH_KEYS:
            raise ValueError(f"unknown driver path {key}")
        if len(values) != FORECAST_YEARS:
            raise ValueError(f"{key} path needs {FORECAST_YEARS} values")
        base[key] = tuple(values)
    years = tuple(
        YearDrivers(
            base["growth"][i],
            base["ebit_margin"][i],
            a.tax,
            base["da_pct"][i],
            base["capex_pct"][i],
            a.nwc_pct,
        )
        for i in range(FORECAST_YEARS)
    )
    return ValuationInputs(
        method=Method.FCFF,
        currency="USD",
        balance_sheet_date=a.balance_sheet_date,
        valuation_date=max(today, a.balance_sheet_date),
        convention=Convention.END_OF_PERIOD,
        # Opening NWC at the same share of revenue, as the classic DCF adapter does.
        # Reported opening lines feed the balance sheet only. FCFF uses the NWC basis
        # above, so these change cash, interest and net income, never the FCFF value.
        operating=Operating(
            revenue_0=a.revenue_0,
            nwc_0=a.revenue_0 * a.nwc_pct,
            years=years,
            debt_0=a.debt,
            cost_of_debt=a.rf + a.spread,
            cash_0=a.cash,
            ppe_net_0=a.ppe_net,
            equity_0=a.equity,
        ),
        terminal=Terminal(TerminalForm.SIMPLE_STEADY_NWC, a.terminal_g),
        shares=Shares(
            a.shares,
            a.shares_date,
            reported_diluted_weighted=a.reported_diluted_shares,
        ),
        discount_rates=(a.wacc,),
        cost_of_equity=a.ke,
        bridge=Bridge(cash=a.cash, debt=a.debt),
        risk_free_rate=a.rf,
    )


def run(
    a: Assumptions,
    today: dt.date,
    *,
    trace: bool = True,
    paths: Mapping[str, Sequence[D]] | None = None,
) -> ValuationResult:
    return run_valuation(engine_inputs(a, today, paths), trace=trace)


@dataclass(frozen=True)
class Belief:
    p10: D
    p50: D
    p90: D
    mean: D
    sd: D
    draws: int
    seed: int
    density: list[tuple[D, D]]


def _percentile(sorted_vals: list[D], pct: int) -> D:
    k = (len(sorted_vals) - 1) * pct / 100
    lo = int(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * D(repr(k - lo))


def belief(a: Assumptions, today: dt.date, seed: int) -> Belief | None:
    """Scenario draws priced by the engine, seeded so a rerun gives the same band."""
    rng = random.Random(seed)
    values: list[D] = []
    rf = a.rf
    for _ in range(DRAWS):
        g0 = D(repr(rng.gauss(float(a.growth0), float(DRAW_SD["growth0"]))))
        margin = D(repr(rng.gauss(float(a.ebit_margin), float(DRAW_SD["ebit_margin"]))))
        wacc = D(repr(rng.gauss(float(a.wacc), float(DRAW_SD["wacc"]))))
        tg = D(repr(rng.gauss(float(a.terminal_g), float(DRAW_SD["terminal_g"]))))
        g0 = min(max(g0, D("-0.10")), D("0.25"))
        margin = max(margin, D("0.01"))
        tg = min(max(tg, D(0)), max(rf - D("0.002"), D(0)))
        wacc = max(wacc, tg + D("0.02"))
        draw = a.with_overrides(
            growth0=g0, ebit_margin=margin, wacc=wacc, terminal_g=tg
        )
        try:
            values.append(run(draw, today, trace=False).per_share.value)
        except Exception:  # a draw the engine rejects is dropped and counted below
            continue
    if len(values) < DRAWS // 2:
        return None
    values.sort()
    n = len(values)
    mean = sum(values, D(0)) / n
    var = sum(((v - mean) ** 2 for v in values), D(0)) / n
    lo, hi = values[0], values[-1]
    width = (hi - lo) / HIST_BINS or D(1)
    counts = [0] * HIST_BINS
    for v in values:
        counts[min(int((v - lo) / width), HIST_BINS - 1)] += 1
    density = [
        (lo + width * (i + D("0.5")), D(c) / (D(n) * width))
        for i, c in enumerate(counts)
    ]
    return Belief(
        p10=_percentile(values, BAND[0]),
        p50=_percentile(values, 50),
        p90=_percentile(values, BAND[1]),
        mean=mean,
        sd=var.sqrt(),
        draws=n,
        seed=seed,
        density=density,
    )


def trend_signal(closes: list[D]) -> tuple[D, str] | None:
    """Price versus its 200-day average: (distance as a fraction, LONG/SHORT)."""
    if len(closes) < TREND_DAYS:
        return None
    avg = sum(closes[-TREND_DAYS:], D(0)) / TREND_DAYS
    if avg == 0:
        return None
    dist = closes[-1] / avg - 1
    return dist, "LONG" if dist > 0 else "SHORT"


def dcf_signal(fair: D, price: D) -> tuple[D, str]:
    gap = fair / price - 1
    if gap >= SIGNAL_GAP:
        return gap, "LONG"
    if gap <= -SIGNAL_GAP:
        return gap, "SHORT"
    return gap, "FLAT"


def band_signal(b: Belief, price: D) -> str:
    if price < b.p10:
        return "LONG"
    if price > b.p90:
        return "SHORT"
    return "FLAT"
