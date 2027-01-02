"""Annual company history from stored SEC facts (``source.reported_facts``).

Each value keeps the tag and accession it came from, so the VAL inputs can cite it.
Nothing is filled in: a line the filings do not report is ``None``.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.orm import Session

from app.api.db.sec_facts import facts as _facts
from app.api.db.sec_facts import latest_by_period as _latest_by_period

FLOW_TAGS: dict[str, list[str]] = {
    "revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "RevenuesNetOfInterestExpense",  # banks
        "InterestAndDividendIncomeOperating",  # banks
        "RealEstateRevenueNet",  # REITs
        "OperatingRevenue",
    ],
    "ebit": ["OperatingIncomeLoss", "OperatingIncomeLossFromContinuingOperations"],
    "interest_expense": ["InterestExpense", "InterestExpenseNonoperating"],
    "pretax": [
        "IncomeLossBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ],
    "tax": ["IncomeTaxExpenseBenefit"],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfSales"],
    "gross_profit": ["GrossProfit"],
    "rd": ["ResearchAndDevelopmentExpense"],
    "sga": ["SellingGeneralAndAdministrativeExpense"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "cfo": ["NetCashProvidedByUsedInOperatingActivities"],
    "cfi": ["NetCashProvidedByUsedInInvestingActivities"],
    "cff": ["NetCashProvidedByUsedInFinancingActivities"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    "dividends": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
    "da": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "DepreciationAndAmortization",
        "Depreciation",
    ],
    # Filers report capex under several tags (Amazon uses ProductiveAssets).
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
        "PropertyPlantAndEquipmentAdditions",
        # REITs report capex as capital improvements and development spend.
        "PaymentsForCapitalImprovements",
        "PaymentsToAcquireAndDevelopRealEstate",
        "PaymentsToDevelopRealEstateAssets",
    ],
}
INSTANT_TAGS: dict[str, list[str]] = {
    # Banks report cash and due-from-banks instead of cash and equivalents.
    "cash": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashAndDueFromBanks",
        "CashCashEquivalentsAndShortTermInvestments",
        "Cash",
        "CashAndCashEquivalentsAtCarryingValueIncludingDiscontinuedOperations",
    ],
    "sti": ["MarketableSecuritiesCurrent", "ShortTermInvestments"],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "debt_noncurrent": ["LongTermDebtNoncurrent"],
    "debt_total_lt": ["LongTermDebt"],
    "debt_current": ["LongTermDebtCurrent", "DebtCurrent"],
    "commercial_paper": ["CommercialPaper"],
    "ppe_net": ["PropertyPlantAndEquipmentNet"],
    "total_assets": ["Assets"],
    "total_liabilities": ["Liabilities"],
    "equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
}
MAX_YEARS = 5
INSTANT_TOLERANCE_DAYS = 10


@dataclass(frozen=True)
class Item:
    value: Decimal
    tag: str
    accession: str


@dataclass
class Year:
    end: dt.date
    items: dict[str, Item] = field(default_factory=dict)

    def get(self, key: str) -> Decimal | None:
        item = self.items.get(key)
        return None if item is None else item.value


def _pick(
    session: Session, cik: str, tags: list[str], want: str
) -> dict[dt.date, Item]:
    """One series per line. Tags are in priority order and fill each other's gaps by
    period, because a filer can switch tag over time (revenue is the usual case)."""
    out: dict[dt.date, Item] = {}
    for tag in tags:
        found = _latest_by_period(session, cik, tag, want)  # type: ignore[arg-type]
        for end, (f, fl) in found.items():
            out.setdefault(end, Item(f.value, f"{f.taxonomy}:{f.tag}", fl.accession))
    return out


def annual_history(
    session: Session, cik: str, max_years: int = MAX_YEARS
) -> list[Year]:
    """Newest-first annual years that have both revenue and operating income."""
    flows = {k: _pick(session, cik, t, "annual") for k, t in FLOW_TAGS.items()}
    # Some filers (IBM) tag no operating income. Fall back to pretax income plus
    # interest expense, flagged on the year and in the run's flags.
    for end, pretax in flows["pretax"].items():
        interest = flows["interest_expense"].get(end)
        if end not in flows["ebit"] and interest is not None:
            flows["ebit"][end] = Item(
                pretax.value + interest.value,
                "derived:pretax+interest_expense",
                pretax.accession,
            )
    # Some filers report no gross profit line. Revenue less cost of revenue is the same
    # figure; it is flagged on the year, like the EBIT fallback above.
    for end, revenue in flows["revenue"].items():
        cost = flows["cost_of_revenue"].get(end)
        if end not in flows["gross_profit"] and cost is not None:
            flows["gross_profit"][end] = Item(
                revenue.value - cost.value,
                "derived:revenue-cost_of_revenue",
                revenue.accession,
            )
    ends = sorted(set(flows["revenue"]) & set(flows["ebit"]), reverse=True)[:max_years]
    instants = {k: _pick(session, cik, t, "instant") for k, t in INSTANT_TAGS.items()}
    years: list[Year] = []
    for end in ends:
        year = Year(end)
        for key, series in flows.items():
            if end in series:
                year.items[key] = series[end]
        for key, series in instants.items():
            # A balance sheet date can sit a few days off the fiscal year end (PG, MMM).
            near = [d for d in series if abs((d - end).days) <= INSTANT_TOLERANCE_DAYS]
            if near:
                year.items[key] = series[min(near, key=lambda d: abs((d - end).days))]
        years.append(year)
    return years


def shares_outstanding(
    session: Session, cik: str
) -> tuple[Decimal, dt.date, str] | None:
    """Latest cover-page share count: (shares, as-of date, accession)."""
    for fact, filing in _facts(session, cik, "EntityCommonStockSharesOutstanding"):
        if fact.taxonomy == "dei":
            return fact.value, fact.period_end, filing.accession
    # Some filers tag only the balance-sheet share count (GE).
    for fact, filing in _facts(session, cik, "CommonStockSharesOutstanding"):
        if fact.taxonomy == "us-gaap":
            return fact.value, fact.period_end, filing.accession
    # SEC's companyfacts carries no cover or balance-sheet count for some filers
    # (META). The latest weighted-average basic count is the closest stored share
    # figure. It is an average over the period, so it is labelled as such.
    for fact, filing in _facts(
        session, cik, "WeightedAverageNumberOfSharesOutstandingBasic"
    ):
        if fact.taxonomy == "us-gaap":
            return fact.value, fact.period_end, filing.accession
    return None


def total_debt(year: Year) -> tuple[Decimal | None, str]:
    """Borrowings at year end and how they were summed (leases are excluded)."""
    cp = year.get("commercial_paper") or Decimal(0)
    nc = year.get("debt_noncurrent")
    if nc is not None:
        cur = year.get("debt_current") or Decimal(0)
        return nc + cur + cp, "noncurrent + current portion + commercial paper"
    lt = year.get("debt_total_lt")
    if lt is not None:
        return lt + cp, "total long-term debt + commercial paper"
    if cp or year.get("debt_current") is not None:
        return (
            year.get("debt_current") or Decimal(0)
        ) + cp, "short-term borrowings only"
    return None, "no debt reported"


def reported_diluted_shares(session: Session, cik: str) -> Decimal | None:
    """Weighted-average diluted shares for the latest annual period, as filed.

    Used only as a cross-check against the engine's implied diluted count; it is never
    substituted for the share count. ``None`` when no annual value is stored.
    """
    found = _latest_by_period(
        session, cik, "WeightedAverageNumberOfDilutedSharesOutstanding", "annual"
    )
    if not found:
        return None
    _end, (fact, _filing) = max(found.items(), key=lambda kv: kv[0])
    return fact.value
