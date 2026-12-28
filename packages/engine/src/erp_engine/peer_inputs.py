"""Peer inputs from the latest annual 10-K facts (issue #719, PR 1 of 3).

Pure Decimal arithmetic, stdlib only. The caller passes the facts it already holds
(one row per reported XBRL value, with its filing's form and filed date) and the
latest price with its date. Nothing here reads a database or a provider.

Rules:
* Only 10-K facts with a full-year period (350 to 380 days) are used.
* For each concept the most recent fiscal year is taken. If two facts disagree for
  that period, the concept is missing (conflict), never a guess.
* EBITDA = operating income + depreciation and amortisation, both from the same
  fiscal year. EBITDA is missing if either part is.
* Total debt = current debt + non-current long-term debt. Missing if either is.
* A missing input stays None with a reason. Nothing is filled with zero.
* ``as_of`` is the filed date of the newest filing used. The source names the form,
  the fiscal year end and the XBRL concepts, so the table can show where each number
  came from.

This is annual, not last-twelve-months. The source string says so.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from erp_engine.multiples import Fundamentals

ANNUAL_FORM = "10-K"
FULL_YEAR_DAYS = (350, 380)

REVENUE = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
)
OPERATING_INCOME = ("OperatingIncomeLoss",)
DEPRECIATION = ("DepreciationDepletionAndAmortization", "DepreciationAndAmortization")
DEBT_CURRENT = ("DebtCurrent", "LongTermDebtCurrent")
DEBT_NONCURRENT = ("LongTermDebtNoncurrent",)
CASH = ("CashAndCashEquivalentsAtCarryingValue",)
DILUTED_SHARES = ("WeightedAverageNumberOfDilutedSharesOutstanding",)
DILUTED_EPS = ("EarningsPerShareDiluted",)


@dataclass(frozen=True, slots=True)
class Fact:
    """One reported XBRL fact, with the filing it came from."""

    tag: str
    value: Decimal
    period_start: date | None
    period_end: date
    form: str
    filed: date


@dataclass(frozen=True, slots=True)
class Picked:
    """The chosen value for one concept, or the reason it is missing."""

    value: Decimal | None
    period_end: date | None
    filed: date | None
    tags: tuple[str, ...]
    reason: str | None


INSTANT_TAGS = frozenset(DEBT_CURRENT + DEBT_NONCURRENT + CASH)


def _is_full_year(fact: Fact) -> bool:
    """Flow facts need a 350-380 day span; balance-sheet instants have no start date."""
    if fact.tag in INSTANT_TAGS:
        return fact.period_start is None
    if fact.period_start is None:
        return False
    days = (fact.period_end - fact.period_start).days
    return FULL_YEAR_DAYS[0] <= days <= FULL_YEAR_DAYS[1]


def _pick(facts: Iterable[Fact], tags: tuple[str, ...], concept: str) -> Picked:
    """Most recent full-year 10-K value for the first tag that has one.

    Tags are tried in order, so the preferred concept wins. Two different values for
    the same period (after the same tag) mean a conflict, and the concept is missing.
    """
    annual = [f for f in facts if f.form == ANNUAL_FORM and _is_full_year(f)]
    for tag in tags:
        rows = [f for f in annual if f.tag == tag]
        if not rows:
            continue
        latest = max(f.period_end for f in rows)
        at_latest = [f for f in rows if f.period_end == latest]
        values = {f.value for f in at_latest}
        if len(values) > 1:
            return Picked(None, latest, None, tags, f"{concept}: conflicting 10-K values")
        best = max(at_latest, key=lambda f: f.filed)
        return Picked(best.value, latest, best.filed, (tag,), None)
    return Picked(None, None, None, tags, f"{concept}: not in the 10-K facts")


def _combine(parts: list[Picked]) -> tuple[Decimal | None, date | None, str | None]:
    """Sum the parts, all for one fiscal year end. Any missing part makes the sum missing."""
    missing = [p for p in parts if p.value is None]
    if missing:
        return None, None, missing[0].reason
    ends = {p.period_end for p in parts}
    if len(ends) != 1:
        return None, None, "fiscal year ends differ between parts"
    return sum((p.value for p in parts), Decimal(0)), parts[0].period_end, None


def annual_fundamentals(
    ticker: str,
    facts: Iterable[Fact],
    price: Decimal | None,
    price_as_of: str | None,
) -> tuple[Fundamentals, dict[str, str | None]]:
    """Build one company's peer inputs from its 10-K facts.

    Returns the Fundamentals for ``peer_multiples`` and a map of input name to its
    reason when missing (None when present), for the table to show.
    """
    facts = list(facts)
    revenue = _pick(facts, REVENUE, "revenue")
    op = _pick(facts, OPERATING_INCOME, "operating income")
    dep = _pick(facts, DEPRECIATION, "depreciation and amortisation")
    ebitda_value, ebitda_end, ebitda_reason = _combine([op, dep])
    debt_cur = _pick(facts, DEBT_CURRENT, "current debt")
    debt_nc = _pick(facts, DEBT_NONCURRENT, "non-current debt")
    debt_value, _, debt_reason = _combine([debt_cur, debt_nc])
    cash = _pick(facts, CASH, "cash")
    shares = _pick(facts, DILUTED_SHARES, "diluted shares")
    eps = _pick(facts, DILUTED_EPS, "diluted EPS")

    filed_dates = [
        p.filed for p in (revenue, op, dep, debt_cur, debt_nc, cash, shares, eps) if p.filed
    ]
    as_of = max(filed_dates).isoformat() if filed_dates else None
    period_ends = {p.period_end for p in (revenue, cash, shares, eps) if p.period_end}
    fy_text = ", ".join(sorted(d.isoformat() for d in period_ends)) or "none"
    source = f"SEC 10-K annual facts, fiscal year end {fy_text}"

    fundamentals = Fundamentals(
        ticker=ticker,
        price=price,
        diluted_shares=shares.value,
        total_debt=debt_value,
        cash=cash.value,
        ltm_revenue=revenue.value,
        ltm_ebitda=ebitda_value,
        ltm_eps=eps.value,
        source=source,
        as_of=as_of if price_as_of is None else max(as_of or "", price_as_of),
    )
    reasons: dict[str, str | None] = {
        "price": None if price is not None else "no price on file",
        "diluted_shares": shares.reason,
        "total_debt": debt_reason,
        "cash": cash.reason,
        "ltm_revenue": revenue.reason,
        "ltm_ebitda": ebitda_reason,
        "ltm_eps": eps.reason,
    }
    return fundamentals, reasons
