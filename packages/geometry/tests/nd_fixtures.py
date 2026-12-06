"""Shared test fixtures for nd_geometry: an offline company with explicit driver ranges."""

from nd_geometry.filings import CompanyInputs, DriverSpec


def company_stub(tg=(0.01, 0.02, 0.03), wacc=(0.08, 0.10, 0.12)) -> CompanyInputs:
    drivers = {
        "revenue_growth": DriverSpec("revenue_growth", 0.02, 0.06, 0.10, "default"),
        "growth_fade_to": DriverSpec("growth_fade_to", 0.0, 0.03, 0.06, "default"),
        "ebit_margin": DriverSpec("ebit_margin", 0.10, 0.20, 0.30, "default"),
        "tax_rate": DriverSpec("tax_rate", 0.20, 0.25, 0.30, "default"),
        "capex_pct": DriverSpec("capex_pct", 0.03, 0.05, 0.07, "default"),
        "da_pct": DriverSpec("da_pct", 0.03, 0.045, 0.06, "default"),
        "nwc_pct": DriverSpec("nwc_pct", 0.05, 0.10, 0.15, "default"),
        "other_reinvest_pct": DriverSpec("other_reinvest_pct", 0.0, 0.0, 0.03, "default"),
        "wacc": DriverSpec("wacc", *wacc, "default"),
        "terminal_growth": DriverSpec("terminal_growth", *tg, "default"),
    }
    return CompanyInputs(
        ticker="TEST",
        name="Test Co",
        cik=0,
        as_of=None,
        fiscal_year_end=None,
        base_revenue=1000.0,
        shares=100.0,
        net_debt=0.0,
        drivers=drivers,
    )
