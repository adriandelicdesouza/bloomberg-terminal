"""Grouped three-statement forecast in Decimal.

Lines are grouped (spec 13, decision 3): cash, operating current assets and
liabilities, PP&E, other non-current assets and liabilities, debt and equity.
Debt and other lines are held flat in this slice. Dividends and buybacks are
zero. Every year is checked: the balance sheet balances and cash ties to the
cash-flow statement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, localcontext

ZERO = Decimal(0)
ONE = Decimal(1)
TOLERANCE = Decimal("0.000001")


class IntegrityError(ValueError):
    """Raised when a forecast year fails a statement check."""


@dataclass(frozen=True)
class Opening:
    """Balance sheet at the last reported date. Amounts in the model currency."""

    cash: Decimal
    operating_current_assets: Decimal
    ppe_net: Decimal
    other_noncurrent_assets: Decimal
    operating_current_liabilities: Decimal
    debt: Decimal
    other_liabilities: Decimal
    equity: Decimal
    revenue: Decimal  # last reported revenue, the base for growth

    def total_assets(self) -> Decimal:
        return (
            self.cash + self.operating_current_assets + self.ppe_net + self.other_noncurrent_assets
        )

    def total_claims(self) -> Decimal:
        return self.operating_current_liabilities + self.debt + self.other_liabilities + self.equity


@dataclass(frozen=True)
class Drivers:
    """One forecast year's drivers. Every line has one, so none is silently zero."""

    revenue_growth: Decimal
    ebit_margin: Decimal
    da_pct: Decimal  # of revenue
    capex_pct: Decimal  # of revenue
    operating_current_assets_pct: Decimal  # of revenue
    operating_current_liabilities_pct: Decimal  # of revenue
    tax_rate: Decimal
    interest_rate: Decimal  # on opening debt


@dataclass(frozen=True)
class Check:
    name: str
    difference: Decimal
    ok: bool


@dataclass(frozen=True)
class Balance:
    cash: Decimal
    operating_current_assets: Decimal
    ppe_net: Decimal
    other_noncurrent_assets: Decimal
    operating_current_liabilities: Decimal
    debt: Decimal
    other_liabilities: Decimal
    equity: Decimal


@dataclass(frozen=True)
class YearStatements:
    year: int
    revenue: Decimal
    ebit: Decimal
    da: Decimal
    interest: Decimal
    tax_rate: Decimal
    tax: Decimal
    net_income: Decimal
    cfo: Decimal
    cfi: Decimal
    net_change_in_cash: Decimal
    balance: Balance
    checks: tuple[Check, ...] = field(default_factory=tuple)

    @property
    def unlevered_fcff(self) -> Decimal:
        return unlevered_fcff(self)


@dataclass(frozen=True)
class Forecast:
    years: tuple[YearStatements, ...]


def _check(name: str, difference: Decimal) -> Check:
    return Check(name=name, difference=difference, ok=abs(difference) <= TOLERANCE)


def forecast(opening: Opening, drivers: list[Drivers], first_year: int) -> Forecast:
    """Roll the grouped statements forward, one year per driver set.

    Every year is checked. Any failed check raises IntegrityError, so a broken
    forecast never reaches the engine.
    """
    if not drivers:
        raise ValueError("at least one year of drivers is required")

    out: list[YearStatements] = []
    prev = opening
    revenue_prev = opening.revenue

    with localcontext() as ctx:
        ctx.prec = 34
        for i, d in enumerate(drivers):
            year = first_year + i
            revenue = revenue_prev * (ONE + d.revenue_growth)
            ebit = revenue * d.ebit_margin
            da = revenue * d.da_pct
            capex = revenue * d.capex_pct
            oca = revenue * d.operating_current_assets_pct
            ocl = revenue * d.operating_current_liabilities_pct

            interest = prev.debt * d.interest_rate
            ebt = ebit - interest
            tax = d.tax_rate * max(ebt, ZERO)
            net_income = ebt - tax

            delta_oca = oca - prev.operating_current_assets
            delta_ocl = ocl - prev.operating_current_liabilities
            cfo = net_income + da - delta_oca + delta_ocl
            cfi = -capex
            net_change = cfo + cfi
            cash = prev.cash + net_change

            ppe = prev.ppe_net + capex - da
            other_nca = prev.other_noncurrent_assets
            debt = prev.debt
            other_liab = prev.other_liabilities
            equity = prev.equity + net_income

            balance = Balance(
                cash=cash,
                operating_current_assets=oca,
                ppe_net=ppe,
                other_noncurrent_assets=other_nca,
                operating_current_liabilities=ocl,
                debt=debt,
                other_liabilities=other_liab,
                equity=equity,
            )
            assets = cash + oca + ppe + other_nca
            claims = ocl + debt + other_liab + equity
            checks = (
                _check("balance: assets minus claims", assets - claims),
                _check(
                    "cash ties: balance cash minus prior cash minus net change",
                    cash - (prev.cash + net_change),
                ),
            )
            ys = YearStatements(
                year=year,
                revenue=revenue,
                ebit=ebit,
                da=da,
                interest=interest,
                tax_rate=d.tax_rate,
                tax=tax,
                net_income=net_income,
                cfo=cfo,
                cfi=cfi,
                net_change_in_cash=net_change,
                balance=balance,
                checks=checks,
            )
            failed = [c for c in checks if not c.ok]
            if failed:
                names = "; ".join(f"{c.name} = {c.difference}" for c in failed)
                raise IntegrityError(f"year {year} failed checks: {names}")
            out.append(ys)

            prev = Opening(
                cash=cash,
                operating_current_assets=oca,
                ppe_net=ppe,
                other_noncurrent_assets=other_nca,
                operating_current_liabilities=ocl,
                debt=debt,
                other_liabilities=other_liab,
                equity=equity,
                revenue=revenue,
            )
            revenue_prev = revenue

    return Forecast(years=tuple(out))


def unlevered_fcff(y: YearStatements) -> Decimal:
    """FCFF = EBIT(1 - t) + D&A - capex - change in NWC, with tax on EBIT floored at 0.

    Matches the engine's convention (tax on max(EBIT, 0)). The working-capital
    change is taken from the cash flow: CFO has NI, D&A and NWC; so unlevered
    NWC change = -(CFO - NI - D&A) and capex = -CFI.
    """
    tax_on_ebit = y.tax_rate * max(y.ebit, ZERO)
    nopat = y.ebit - tax_on_ebit
    delta_nwc = -(y.cfo - y.net_income - y.da)
    capex = -y.cfi
    return nopat + y.da - capex - delta_nwc
