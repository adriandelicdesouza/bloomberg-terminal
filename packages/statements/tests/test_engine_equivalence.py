"""The three-statement model reproduces erp_engine's FCFF when its drivers are the same.

Spec 13 acceptance: with lease-free, SBC-free drivers and one NWC line, the statements
package and erp_engine.project() give the same unlevered FCFF for every year. This is a
test-only import of erp_engine: the package itself never imports it.
"""

from __future__ import annotations

from decimal import Decimal as D

from erp_engine.core.trace import Trace
from erp_engine.core.validation import ValidationReport
from erp_engine.forecast import project
from erp_engine.inputs import Leases, Operating, SbcTreatment, YearDrivers

from statements import Drivers, Opening, forecast


def _engine_fcff(revenue_0, nwc_0, years):
    op = Operating(
        revenue_0=revenue_0,
        nwc_0=nwc_0,
        years=tuple(years),
        sbc_treatment=SbcTreatment.EXPENSE,
    )
    rows = project(op, Leases(), ValidationReport(), Trace())
    return [r.fcff for r in rows]


def _statements_fcff(revenue_0, nwc_0, years):
    # Put all NWC in the operating current assets line; liabilities zero, so
    # nwc_pct maps to operating_current_assets_pct and the change matches.
    opening = Opening(
        cash=D(0),
        operating_current_assets=nwc_0,
        ppe_net=D(0),
        other_noncurrent_assets=D(0),
        operating_current_liabilities=D(0),
        debt=D(0),
        other_liabilities=D(0),
        equity=nwc_0,  # balances: assets = claims
        revenue=revenue_0,
    )
    drivers = [
        Drivers(
            revenue_growth=y.growth,
            ebit_margin=y.ebit_margin,
            da_pct=y.da_pct,
            capex_pct=y.capex_pct,
            operating_current_assets_pct=y.nwc_pct,
            operating_current_liabilities_pct=D(0),
            tax_rate=y.tax_rate,
            interest_rate=D(0),
        )
        for y in years
    ]
    f = forecast(opening, drivers, first_year=1)
    return [y.unlevered_fcff for y in f.years]


def test_fcff_matches_engine_for_lease_and_sbc_free_drivers():
    years = [
        YearDrivers(
            growth=D("0.08"),
            ebit_margin=D("0.22"),
            tax_rate=D("0.21"),
            da_pct=D("0.04"),
            capex_pct=D("0.05"),
            nwc_pct=D("0.10"),
        ),
        YearDrivers(
            growth=D("0.06"),
            ebit_margin=D("0.24"),
            tax_rate=D("0.21"),
            da_pct=D("0.04"),
            capex_pct=D("0.05"),
            nwc_pct=D("0.10"),
        ),
        YearDrivers(
            growth=D("0.03"),
            ebit_margin=D("0.25"),
            tax_rate=D("0.21"),
            da_pct=D("0.04"),
            capex_pct=D("0.045"),
            nwc_pct=D("0.10"),
        ),
    ]
    revenue_0, nwc_0 = D("1000"), D("100")
    engine = _engine_fcff(revenue_0, nwc_0, years)
    ours = _statements_fcff(revenue_0, nwc_0, years)
    assert len(engine) == len(ours) == 3
    for e, o in zip(engine, ours, strict=True):
        assert abs(e - o) < D("0.000001"), (e, o)
