"""Grouped three-statement roll-forward in Decimal (docs/spec/13-three-statement-model.md).

The engine's operating forecast (``forecast.project``) is built on this roll. Each forecast
year's income statement and cash flow feed a balance sheet, and every year is checked: the
balance sheet balances and cash ties to the cash-flow statement. A failed check raises, so
an inconsistent forecast never reaches a valuation.

Scope of this module (stdlib only):

* Operating lines are forecast: revenue, EBIT (lease-adjusted), D&A (lease-adjusted), capex,
  operating current assets and liabilities, SBC, tax on EBIT.
* Debt and other non-current lines are held flat. Interest is zero because the engine's
  inputs carry no debt schedule. A debt schedule is a later change.
* The opening balance sheet is built from the engine's NWC input, or from reported lines
  via :meth:`Opening.from_balance_sheet`. Without reported lines, equity is the plug;
  with them, any residual gap is an explicit balancing plug on a non-operating line.
  Neither plug changes FCFF, because FCFF uses only operating flows and NWC changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal(0)
ONE = Decimal(1)
TOLERANCE = Decimal("0.000001")


class StatementIntegrityError(ValueError):
    """Raised when a forecast year fails a statement check."""


@dataclass(frozen=True)
class Opening:
    cash: Decimal
    operating_current_assets: Decimal
    ppe_net: Decimal
    other_noncurrent_assets: Decimal
    operating_current_liabilities: Decimal
    debt: Decimal
    other_liabilities: Decimal
    equity: Decimal

    # Balancing plug used by ``from_balance_sheet`` ("" when the opening balances itself).
    plug_line: str = ""
    plug_amount: Decimal = ZERO

    @classmethod
    def from_nwc(cls, nwc_0: Decimal, debt_0: Decimal = ZERO) -> Opening:
        """Opening balance sheet from the NWC and debt inputs; equity is the plug."""
        return cls(
            cash=ZERO,
            operating_current_assets=nwc_0,
            ppe_net=ZERO,
            other_noncurrent_assets=ZERO,
            operating_current_liabilities=ZERO,
            debt=debt_0,
            other_liabilities=ZERO,
            equity=nwc_0 - debt_0,  # plug: assets (NWC) minus debt
        )

    @classmethod
    def from_balance_sheet(
        cls,
        *,
        nwc_0: Decimal,
        debt_0: Decimal,
        cash_0: Decimal | None = None,
        ppe_net_0: Decimal | None = None,
        other_noncurrent_assets_0: Decimal | None = None,
        operating_current_assets_0: Decimal | None = None,
        operating_current_liabilities_0: Decimal | None = None,
        other_liabilities_0: Decimal | None = None,
        equity_0: Decimal | None = None,
    ) -> Opening:
        """Opening balance sheet from reported lines, falling back to :meth:`from_nwc`.

        Any line left ``None`` is zero, except when every line is ``None``: then the
        result is exactly ``from_nwc(nwc_0, debt_0)``. Lines given are used as reported.
        The gap between reported assets and claims is an explicit balancing plug, never
        cash, debt or the operating lines: a claims surplus goes to
        ``other_noncurrent_assets`` and an assets surplus goes to ``other_liabilities``.
        Debt is always ``debt_0``.
        """
        lines = (
            cash_0,
            ppe_net_0,
            other_noncurrent_assets_0,
            operating_current_assets_0,
            operating_current_liabilities_0,
            other_liabilities_0,
            equity_0,
        )
        if all(v is None for v in lines):
            return cls.from_nwc(nwc_0, debt_0)
        cash = ZERO if cash_0 is None else cash_0
        ppe = ZERO if ppe_net_0 is None else ppe_net_0
        onca = ZERO if other_noncurrent_assets_0 is None else other_noncurrent_assets_0
        oca = nwc_0 if operating_current_assets_0 is None else operating_current_assets_0
        ocl = ZERO if operating_current_liabilities_0 is None else operating_current_liabilities_0
        oliab = ZERO if other_liabilities_0 is None else other_liabilities_0
        if equity_0 is None:
            # Equity unreported: it is the plug, as in from_nwc.
            equity = cash + oca + ppe + onca - ocl - debt_0 - oliab
            return cls(
                cash=cash,
                operating_current_assets=oca,
                ppe_net=ppe,
                other_noncurrent_assets=onca,
                operating_current_liabilities=ocl,
                debt=debt_0,
                other_liabilities=oliab,
                equity=equity,
                plug_line="equity (unreported)",
                plug_amount=equity,
            )
        gap = (ocl + debt_0 + oliab + equity_0) - (cash + oca + ppe + onca)
        if gap > ZERO:
            onca, plug_line = onca + gap, "other_noncurrent_assets"
        elif gap < ZERO:
            oliab, plug_line = oliab - gap, "other_liabilities"
        else:
            plug_line = ""
        return cls(
            cash=cash,
            operating_current_assets=oca,
            ppe_net=ppe,
            other_noncurrent_assets=onca,
            operating_current_liabilities=ocl,
            debt=debt_0,
            other_liabilities=oliab,
            equity=equity_0,
            plug_line=plug_line,
            plug_amount=abs(gap),
        )


@dataclass(frozen=True)
class YearFlows:
    """One year's operating flows, already lease-adjusted by the caller."""

    revenue: Decimal
    ebit: Decimal
    da: Decimal
    capex: Decimal
    operating_current_assets: Decimal  # level at year end
    operating_current_liabilities: Decimal  # level at year end
    tax_rate: Decimal
    sbc: Decimal
    sbc_add_back: bool
    interest_rate: Decimal = ZERO  # on opening debt; debt is held flat


@dataclass(frozen=True)
class Check:
    name: str
    difference: Decimal
    ok: bool


@dataclass(frozen=True)
class YearStatements:
    revenue: Decimal
    ebit: Decimal
    da: Decimal
    capex: Decimal
    interest: Decimal
    unlevered_tax: Decimal  # tax on EBIT, used for FCFF
    tax: Decimal  # tax on EBT, used for net income
    net_income: Decimal
    cfo: Decimal
    cfi: Decimal
    net_change_in_cash: Decimal
    cash: Decimal
    operating_current_assets: Decimal
    operating_current_liabilities: Decimal
    ppe_net: Decimal
    equity: Decimal
    delta_nwc: Decimal
    checks: tuple[Check, ...]

    @property
    def unlevered_fcff(self) -> Decimal:
        """NOPAT + D&A − capex − ΔNWC (+ SBC when added back). Tax on EBIT floored at 0."""
        nopat = self.ebit - self.unlevered_tax
        return nopat + self.da - self.capex - self.delta_nwc + self.sbc_add_back_amount

    sbc_add_back_amount: Decimal = ZERO


def _check(name: str, difference: Decimal) -> Check:
    return Check(name=name, difference=difference, ok=abs(difference) <= TOLERANCE)


def roll(opening: Opening, years: list[YearFlows]) -> tuple[YearStatements, ...]:
    """Roll the grouped statements forward and check every year. Raises on failure."""
    out: list[YearStatements] = []
    prev = opening
    for i, f in enumerate(years, start=1):
        interest = prev.debt * f.interest_rate
        ebt = f.ebit - interest
        unlevered_tax = f.tax_rate * max(f.ebit, ZERO)
        tax = f.tax_rate * max(ebt, ZERO)
        net_income = ebt - tax
        sbc_non_cash = f.sbc if f.sbc_add_back else ZERO

        delta_oca = f.operating_current_assets - prev.operating_current_assets
        delta_ocl = f.operating_current_liabilities - prev.operating_current_liabilities
        delta_nwc = delta_oca - delta_ocl
        cfo = net_income + f.da + sbc_non_cash - delta_nwc
        cfi = -f.capex
        net_change = cfo + cfi
        cash = prev.cash + net_change

        ppe = prev.ppe_net + f.capex - f.da
        equity = prev.equity + net_income + sbc_non_cash

        assets = cash + f.operating_current_assets + ppe + prev.other_noncurrent_assets
        claims = f.operating_current_liabilities + prev.debt + prev.other_liabilities + equity
        checks = (
            _check(f"year {i} balance: assets minus claims", assets - claims),
            _check(f"year {i} cash ties to cash flow", cash - (prev.cash + net_change)),
        )
        failed = [c for c in checks if not c.ok]
        if failed:
            names = "; ".join(f"{c.name} = {c.difference}" for c in failed)
            raise StatementIntegrityError(names)

        out.append(
            YearStatements(
                revenue=f.revenue,
                ebit=f.ebit,
                da=f.da,
                capex=f.capex,
                interest=interest,
                unlevered_tax=unlevered_tax,
                tax=tax,
                net_income=net_income,
                cfo=cfo,
                cfi=cfi,
                net_change_in_cash=net_change,
                cash=cash,
                operating_current_assets=f.operating_current_assets,
                operating_current_liabilities=f.operating_current_liabilities,
                ppe_net=ppe,
                equity=equity,
                delta_nwc=delta_nwc,
                checks=checks,
                sbc_add_back_amount=sbc_non_cash,
            )
        )
        prev = Opening(
            cash=cash,
            operating_current_assets=f.operating_current_assets,
            ppe_net=ppe,
            other_noncurrent_assets=prev.other_noncurrent_assets,
            operating_current_liabilities=f.operating_current_liabilities,
            debt=prev.debt,
            other_liabilities=prev.other_liabilities,
            equity=equity,
            plug_line=prev.plug_line,
            plug_amount=prev.plug_amount,
        )
    return tuple(out)
