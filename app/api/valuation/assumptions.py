"""Derive the engine's drivers from stored history and market inputs, with a source note
for every one.

The defaults below are *assumptions*, not data. Each is listed in the run's inputs with
its rule so it can be changed (what-if) or replaced by a better source later. The
discount rate uses the engine's own CAPM and WACC functions.
"""

from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass, field, replace
from decimal import Decimal

from erp_engine.core.errors import EngineError
from erp_engine.core.validation import ValidationReport
from erp_engine.wacc import (
    EquityInputs,
    ErpBasis,
    blume,
    cost_of_equity,
    synthetic_spread,
    weighted_average_cost_of_capital,
)

from app.api.valuation.history import Year, total_debt

D = Decimal
FORECAST_YEARS = 5
CAGR_YEARS = 3  # newest intervals used for the revenue growth start
GROWTH_CLIP = (D("-0.05"), D("0.15"))
MARGIN_YEARS = 3
TAX_CLIP = (D("0.10"), D("0.40"))
TAX_USABLE_MAX = D("0.50")
STATUTORY_TAX = D("0.21")  # US federal rate, used only when no history is usable
TERMINAL_G_CAP = D("0.025")
TERMINAL_G_FLOOR = D("0.01")
BETA_BOUNDS = (D("0.5"), D("2.0"))
CREDIT_SPREAD = D("0.015")  # flat fallback spread, used only when no coverage is usable
# Damodaran-style large-cap interest-coverage schedule: (minimum EBIT/interest, spread).
# Ascending by minimum; the last row whose minimum the coverage meets applies. These are
# approximate rows from the published large-firm table, not a fetched source. They are
# shown in the run's notes and should be checked against the current published table.
DEFAULT_SPREAD_TABLE: tuple[tuple[D, D], ...] = (
    (D("-1000"), D("0.1200")),
    (D("0.2"), D("0.1000")),
    (D("0.5"), D("0.0800")),
    (D("0.8"), D("0.0600")),
    (D("1.25"), D("0.0475")),
    (D("1.5"), D("0.0400")),
    (D("1.75"), D("0.0325")),
    (D("2.0"), D("0.0300")),
    (D("2.25"), D("0.0250")),
    (D("2.5"), D("0.0225")),
    (D("3.0"), D("0.0200")),
    (D("4.25"), D("0.0150")),
    (D("5.5"), D("0.0120")),
    (D("6.5"), D("0.0100")),
    (D("8.5"), D("0.0078")),
)
MAX_DEBT_WEIGHT = D("0.5")


class Unavailable(Exception):
    """A run cannot be built; the message is shown to the user as the reason."""


@dataclass(frozen=True)
class Market:
    rf: D | None  # fraction
    rf_date: dt.date | None
    erp: D | None  # fraction
    erp_date: dt.date | None
    beta_raw: D | None
    price: D | None
    price_date: dt.date | None


@dataclass(frozen=True)
class Note:
    key: str
    label: str
    value: str  # decimal string
    source: str
    as_of: str
    rule: str


@dataclass(frozen=True)
class Assumptions:
    """Everything the engine run depends on. Rates are fractions."""

    revenue_0: D
    growth0: D
    terminal_g: D
    ebit_margin: D
    tax: D
    da_pct: D
    capex_pct: D
    nwc_pct: D
    rf: D
    beta: D
    erp: D
    spread: D
    ke: D
    wacc: D
    cash: D
    debt: D
    shares: D
    shares_date: dt.date
    balance_sheet_date: dt.date
    price: D | None
    notes: tuple[Note, ...] = field(default_factory=tuple)
    flags: tuple[str, ...] = field(default_factory=tuple)
    # Reported opening balance-sheet lines (None when the filings do not report them).
    ppe_net: D | None = None
    equity: D | None = None
    total_assets: D | None = None
    total_liabilities: D | None = None
    operating_current_assets: D | None = None
    operating_current_liabilities: D | None = None
    reported_diluted_shares: D | None = None

    def with_overrides(self, **kw: D) -> Assumptions:
        return replace(self, **kw)


def _median(values: list[D]) -> D | None:
    return statistics.median(values) if values else None


def _ratio(num: D | None, den: D | None) -> D | None:
    if num is None or den is None or den == 0:
        return None
    return num / den


def capm_wacc(
    rf: D,
    beta: D,
    erp: D,
    spread: D,
    tax: D,
    equity_value: D,
    debt_value: D,
) -> tuple[D, D, tuple[str, ...]]:
    """(Ke, WACC, flags) from the engine's CAPM and WACC. The debt weight is capped."""
    flags: list[str] = []
    ke = cost_of_equity(
        EquityInputs(
            risk_free_rate=rf,
            rf_currency="USD",
            cash_flow_currency="USD",
            beta_levered=beta,
            erp_basis=ErpBasis.MATURE_PLUS_CRP,
            mature_erp=erp,
        ),
        ValidationReport(),
    ).value
    weight_debt = debt_value
    if equity_value > 0 and debt_value / (debt_value + equity_value) > MAX_DEBT_WEIGHT:
        weight_debt = equity_value  # caps the debt weight at one half
        flags.append("debt_weight_capped")
    result = weighted_average_cost_of_capital(
        cost_of_equity_value=ke,
        pre_tax_cost_of_debt=rf + spread,
        marginal_tax_rate=tax,
        equity_value=equity_value,
        debt_value=weight_debt,
    )
    return ke, result.wacc, tuple(flags)


def adjusted_beta(raw: D | None) -> tuple[D, str]:
    if raw is None:
        return D(1), "no beta available; 1.0 assumed"
    adj = min(max(blume(raw), BETA_BOUNDS[0]), BETA_BOUNDS[1])
    return adj, f"Yahoo 5y monthly beta {raw:.3f}, Blume-adjusted, held to 0.5-2.0"


def _operating_ca(y: Year) -> D | None:
    """Current assets less cash and short-term investments (the NWC basis)."""
    ca = y.get("current_assets")
    if ca is None or y.get("cash") is None:
        return None
    return ca - y.get("cash") - (y.get("sti") or D(0))


def _operating_cl(y: Year) -> D | None:
    """Current liabilities less short-term debt and commercial paper."""
    cl = y.get("current_liabilities")
    if cl is None:
        return None
    return cl - (y.get("debt_current") or D(0)) - (y.get("commercial_paper") or D(0))


def _credit_spread(latest: Year, flags: list[str]) -> tuple[D, str, str]:
    """(spread, source, rule). Coverage = EBIT / interest expense from the latest year.

    The schedule is used only when EBIT is positive and interest expense is positive;
    otherwise the flat fallback applies and ``spread_defaulted`` is flagged."""
    ebit = latest.get("ebit")
    interest = latest.get("interest_expense")
    if ebit is None or interest is None or interest <= 0 or ebit <= 0:
        flags.append("spread_defaulted")
        why = (
            "interest expense not reported"
            if interest is None
            else "interest expense is zero"
            if interest == 0
            else "interest expense is negative"
            if interest < 0
            else "operating income is not positive"
        )
        return (
            CREDIT_SPREAD,
            "assumption",
            f"flat fallback {CREDIT_SPREAD}; {why} so interest coverage is not usable",
        )
    coverage = ebit / interest
    spread = synthetic_spread(coverage, DEFAULT_SPREAD_TABLE)
    return (
        spread,
        "Damodaran-style coverage schedule (approximate)",
        f"interest coverage {coverage.quantize(D('0.01'))}x (EBIT / interest expense, "
        "latest year) mapped to the large-cap spread table",
    )


# Market inputs older than these are still used (nothing is substituted) but flagged, so
# a run built on a stale price or yield is never presented as current.
PRICE_MAX_AGE_DAYS = 7
RF_MAX_AGE_DAYS = 14


def staleness_flags(market: Market, today: dt.date) -> list[str]:
    """Flags for market inputs whose as-of date is older than the allowed age."""
    flags: list[str] = []
    if (
        market.price_date is not None
        and (today - market.price_date).days > PRICE_MAX_AGE_DAYS
    ):
        flags.append("price_stale")
    if market.rf_date is not None and (today - market.rf_date).days > RF_MAX_AGE_DAYS:
        flags.append("rf_stale")
    return flags


def derive(
    years: list[Year],
    shares: tuple[D, dt.date, str] | None,
    market: Market,
    today: dt.date,
    reported_diluted_shares: D | None = None,
) -> Assumptions:
    """Build the assumptions or raise :class:`Unavailable` with the reason."""
    if len(years) < CAGR_YEARS + 1:
        if not years:
            raise Unavailable(
                "the filings report no revenue and operating income in the lines the "
                "valuation reads (revenue, operating income, or pretax income plus "
                "interest); the statements tab shows what was filed"
            )
        raise Unavailable(
            f"needs {CAGR_YEARS + 1} annual periods with revenue and operating income; "
            f"{len(years)} stored"
        )
    if market.rf is None or market.rf_date is None:
        raise Unavailable("no risk-free rate stored (FRED DGS10)")
    if market.erp is None or market.erp_date is None:
        raise Unavailable("no equity risk premium stored (Damodaran implied ERP)")
    if market.price is None or market.price_date is None:
        raise Unavailable("no price stored, so the market value of equity is unknown")
    if shares is None:
        raise Unavailable("no shares-outstanding fact stored")
    latest = years[0]
    revenue_0 = latest.get("revenue")
    cash = latest.get("cash")
    if revenue_0 is None or revenue_0 <= 0:
        raise Unavailable("latest annual revenue is not positive")
    if cash is None:
        raise Unavailable(
            "no cash balance in the lines the valuation reads (cash and cash "
            "equivalents, cash and due from banks, cash and short-term investments); "
            "it is not assumed to be zero"
        )
    notes: list[Note] = []
    flags: list[str] = staleness_flags(market, today)
    as_of = latest.end.isoformat()
    sec = "SEC companyfacts"

    def note(key: str, label: str, value: D, source: str, when: str, rule: str) -> None:
        notes.append(Note(key, label, str(value), source, when, rule))

    # Revenue growth: trailing CAGR, fading linearly to the terminal rate.
    n = min(CAGR_YEARS, len(years) - 1)
    oldest = years[n].get("revenue")
    if oldest is None or oldest <= 0:
        raise Unavailable("no usable revenue base for the growth rate")
    cagr = (revenue_0 / oldest) ** (D(1) / D(n)) - 1
    growth0 = min(max(cagr, GROWTH_CLIP[0]), GROWTH_CLIP[1])
    if growth0 != cagr:
        flags.append("growth_clipped")
    note(
        "growth",
        "Year-1 revenue growth",
        growth0,
        sec,
        as_of,
        f"{n}-year revenue CAGR {cagr:.4f}, held to "
        f"{GROWTH_CLIP[0]}..{GROWTH_CLIP[1]}; fades linearly to terminal "
        "growth by year 5",
    )

    margins = [
        m
        for y in years[:MARGIN_YEARS]
        if (m := _ratio(y.get("ebit"), y.get("revenue"))) is not None
    ]
    if not margins:
        raise Unavailable("no operating margin history")
    ebit_margin = sum(margins, D(0)) / len(margins)
    derived_ebit = any(
        y.items["ebit"].tag.startswith("derived:") for y in years[:MARGIN_YEARS]
    )
    if derived_ebit:
        flags.append("ebit_derived")
    note(
        "ebit_margin",
        "Operating (EBIT) margin",
        ebit_margin,
        sec,
        as_of,
        f"mean of the last {len(margins)} annual operating margins, held flat"
        + (
            "; operating income is not tagged, so pretax income plus interest "
            "expense is used"
            if derived_ebit
            else ""
        ),
    )

    rates = []
    for y in years:
        r = _ratio(y.get("tax"), y.get("pretax"))
        pretax = y.get("pretax")
        if (
            r is not None
            and pretax is not None
            and pretax > 0
            and 0 <= r <= TAX_USABLE_MAX
        ):
            rates.append(r)
    if rates:
        tax = min(max(_median(rates) or STATUTORY_TAX, TAX_CLIP[0]), TAX_CLIP[1])
        tax_rule = f"median effective rate of {len(rates)} usable years, held to 10-40%"
    else:
        tax = STATUTORY_TAX
        flags.append("tax_default")
        tax_rule = "no usable tax history; US federal statutory rate assumed"
    note("tax", "Tax rate", tax, sec, as_of, tax_rule)

    # Capex is a cash outflow. Some XBRL facts carry it negative; the magnitude is used
    # so the driver is never negative, and the sign flip is flagged.
    capex_ratios: list[D] = []
    for y in years:
        capex = y.get("capex")
        if capex is not None and capex < 0:
            if "capex_sign_normalized" not in flags:
                flags.append("capex_sign_normalized")
        if (
            r := _ratio(None if capex is None else abs(capex), y.get("revenue"))
        ) is not None:
            capex_ratios.append(r)
    if not capex_ratios:
        raise Unavailable("no capital expenditure reported")
    capex_pct = _median(capex_ratios) or D(0)
    note(
        "capex_pct",
        "Capex % of revenue",
        capex_pct,
        sec,
        as_of,
        f"median of {len(capex_ratios)} annual ratios of |capex| / revenue",
    )

    da_ratios = [
        r for y in years if (r := _ratio(y.get("da"), y.get("revenue"))) is not None
    ]
    if da_ratios:
        da_pct = _median(da_ratios) or D(0)
        da_rule = f"median of {len(da_ratios)} annual ratios"
    else:
        da_pct = capex_pct
        flags.append("da_assumed_equal_capex")
        da_rule = "D&A not reported; set equal to capex (steady state)"
    note("da_pct", "D&A % of revenue", da_pct, sec, as_of, da_rule)

    nwc_ratios = []
    for y in years:
        ca, cl, ch = (
            y.get("current_assets"),
            y.get("current_liabilities"),
            y.get("cash"),
        )
        if ca is None or cl is None or ch is None:
            continue
        sti = y.get("sti") or D(0)
        short_debt = (y.get("debt_current") or D(0)) + (
            y.get("commercial_paper") or D(0)
        )
        nwc = (ca - ch - sti) - (cl - short_debt)
        if (r := _ratio(nwc, y.get("revenue"))) is not None:
            nwc_ratios.append(r)
    if nwc_ratios:
        nwc_pct = _median(nwc_ratios) or D(0)
        nwc_rule = (
            f"median of {len(nwc_ratios)} years of (current assets - cash - short-term "
            "investments) - (current liabilities - short-term debt), over revenue"
        )
    else:
        nwc_pct = D(0)
        flags.append("nwc_assumed_zero")
        nwc_rule = "working capital not reported; zero assumed"
    note("nwc_pct", "Net working capital % of revenue", nwc_pct, sec, as_of, nwc_rule)

    terminal_g = min(TERMINAL_G_CAP, market.rf - D("0.005"))
    terminal_g = max(terminal_g, TERMINAL_G_FLOOR)
    note(
        "terminal_growth",
        "Terminal growth",
        terminal_g,
        "assumption",
        today.isoformat(),
        "min(2.5%, risk-free - 0.5%), floor 1%",
    )

    sti = latest.get("sti") or D(0)
    debt, debt_rule = total_debt(latest)
    if debt is None:
        debt = D(0)
        flags.append("debt_not_reported")
    note("debt", "Borrowings", debt, sec, as_of, debt_rule + "; leases excluded")
    note(
        "cash",
        "Cash and short-term investments",
        cash + sti,
        sec,
        as_of,
        "cash + marketable securities",
    )

    spread, spread_source, spread_rule = _credit_spread(latest, flags)

    beta, beta_rule = adjusted_beta(market.beta_raw)
    if market.beta_raw is None:
        flags.append("beta_assumed")
    market_cap = market.price * shares[0]
    try:
        ke, wacc, wacc_flags = capm_wacc(
            market.rf, beta, market.erp, spread, tax, market_cap, debt
        )
    except EngineError as exc:
        raise Unavailable(f"discount rate could not be built: {exc}") from exc
    flags.extend(wacc_flags)
    note(
        "rf",
        "Risk-free rate (10y Treasury)",
        market.rf,
        "FRED DGS10",
        market.rf_date.isoformat(),
        "latest non-missing daily value",
    )
    note(
        "erp",
        "Equity risk premium",
        market.erp,
        "Damodaran implied ERP (FCFE)",
        market.erp_date.isoformat(),
        "latest year-end value",
    )
    note("beta", "Beta", beta, "Yahoo (unofficial)", today.isoformat(), beta_rule)
    note("spread", "Credit spread", spread, spread_source, as_of, spread_rule)
    note(
        "ke",
        "Cost of equity",
        ke,
        "erp_engine CAPM",
        today.isoformat(),
        "rf + beta x ERP",
    )
    note(
        "wacc",
        "WACC",
        wacc,
        "erp_engine WACC",
        today.isoformat(),
        "market-value weights, debt weight capped at 50%",
    )
    return Assumptions(
        revenue_0=revenue_0,
        growth0=growth0,
        terminal_g=terminal_g,
        ebit_margin=ebit_margin,
        tax=tax,
        da_pct=da_pct,
        capex_pct=capex_pct,
        nwc_pct=nwc_pct,
        rf=market.rf,
        beta=beta,
        erp=market.erp,
        spread=spread,
        ke=ke,
        wacc=wacc,
        cash=cash + sti,
        debt=debt,
        shares=shares[0],
        shares_date=shares[1],
        balance_sheet_date=latest.end,
        price=market.price,
        notes=tuple(notes),
        flags=tuple(flags),
        ppe_net=latest.get("ppe_net"),
        equity=latest.get("equity"),
        total_assets=latest.get("total_assets"),
        total_liabilities=latest.get("total_liabilities"),
        operating_current_assets=_operating_ca(latest),
        operating_current_liabilities=_operating_cl(latest),
        reported_diluted_shares=reported_diluted_shares,
    )
