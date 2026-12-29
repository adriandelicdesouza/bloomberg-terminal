"""Security fundamentals, ownership, insider and short-interest routes (#216).

Reads only: every value comes from ``source.*`` and ``fin.*`` as already
ingested by the SEC adapters (#83 companyfacts, #84 13F, #85 Form 4) and the
short-interest store (#86, terms undecided). Every value that can be missing
is a ``Val`` wrapper: ``ok`` with source and as-of, or ``unavailable`` with a
reason. Nothing is filled in or guessed.

Money and ratios are Decimal end to end; the browser does no arithmetic.
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, localcontext
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from platform_data.adapters.sec import load_user_agent, validate_user_agent
from platform_data.provider import ProviderError
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app.api import sec_restatements
from app.api.cik import resolve_cik
from app.api.db.models_ref import Instrument, InstrumentIdentifier
from app.api.db.models_source import (
    Filing,
    FilingSectionDiff,
    Holding13F,
    InsiderTx,
    ReportedFact,
)
from app.api.db.models_source import ShortInterest as ShortRow
from app.api.deps import SessionDep, iso, money, not_found
from app.worker import ondemand

router = APIRouter(prefix="/api/fa", tags=["security"])

SEC_SOURCE = "SEC companyfacts"
SEC_13F = "SEC 13F"
SEC_FORM4 = "SEC Form 4"
FINRA_TERMS_REASON = "FINRA short-interest terms not decided (#86)"
NON_US = "non_us_filer"
US_PERIODIC = {"10-K", "10-K/A", "10-Q", "10-Q/A"}
FOREIGN_PERIODIC = {"20-F", "40-F", "6-K"}
DEC4 = Decimal("0.0001")
DEC6 = Decimal("0.000001")


# ----------------------------------------------------------------- Val helpers
def ok(
    value: str, source: str, as_of: str | None, flags: list[str] | None = None
) -> dict:
    out: dict[str, Any] = {
        "status": "ok",
        "value": value,
        "source": source,
        "as_of": as_of or "",
    }
    if flags:
        out["flags"] = flags
    return out


def miss(reason: str, source: str | None = None, as_of: str | None = None) -> dict:
    out: dict[str, Any] = {"status": "unavailable", "reason": reason}
    if source:
        out["source"] = source
    if as_of:
        out["as_of"] = as_of
    return out


def _max_iso(*values: str | None) -> str | None:
    present = [v for v in values if v]
    return max(present) if present else None


def _envelope(status: str, reason: str | None = None, **body: Any) -> dict:
    out: dict[str, Any] = {"status": status, **body}
    if reason:
        out["reason"] = reason
    return out


# ------------------------------------------------------------ shared lookups
def _instrument(session: Session, instrument_id: int) -> Instrument:
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    return inst


def _identifier(session: Session, instrument_id: int, scheme: str) -> str | None:
    return session.scalar(
        select(InstrumentIdentifier.value)
        .where(
            InstrumentIdentifier.instrument_id == instrument_id,
            InstrumentIdentifier.scheme == scheme,
            InstrumentIdentifier.valid_to.is_(None),
        )
        .order_by(InstrumentIdentifier.valid_from.desc())
        .limit(1)
    )


def _sec_problem() -> str | None:
    """The health reason when the SEC User-Agent is not configured, else None."""
    try:
        validate_user_agent(load_user_agent())
    except ProviderError as exc:
        return exc.message
    return None


def _cik(session: Session, instrument_id: int) -> tuple[str | None, str | None]:
    """(cik, problem). Stored CIK first, else the SEC ticker list (app/api/cik.py)."""
    return resolve_cik(session, _instrument(session, instrument_id))


def _is_non_us(session: Session, cik: str) -> bool:
    forms = set(
        session.scalars(select(Filing.form).where(Filing.cik == cik).distinct())
    )
    return bool(forms & FOREIGN_PERIODIC) and not (forms & US_PERIODIC)


def _facts(session: Session, cik: str, tag: str) -> list[tuple[ReportedFact, Filing]]:
    """Dimensionless facts for one tag, newest period first, then newest filing."""
    rows = session.execute(
        select(ReportedFact, Filing)
        .join(Filing, Filing.id == ReportedFact.filing_id)
        .where(
            Filing.cik == cik,
            ReportedFact.tag == tag,
            ReportedFact.dimension.is_(None),
        )
        .order_by(
            ReportedFact.period_end.desc(),
            Filing.filed_date.desc(),
            ReportedFact.id.desc(),
        )
    ).all()
    return [(f, fl) for f, fl in rows]


def _latest_by_period(
    session: Session,
    cik: str,
    tag: str,
    want: Literal["annual", "quarterly", "instant"],
) -> dict[dt.date, tuple[ReportedFact, Filing]]:
    """Latest-filed value per period end for one tag and kind (latest-reported)."""
    out: dict[dt.date, tuple[ReportedFact, Filing]] = {}
    for fact, filing in _facts(session, cik, tag):
        if want == "instant":
            if fact.period_start is not None:
                continue
        else:
            if fact.period_start is None:
                continue
            days = (fact.period_end - fact.period_start).days
            if want == "annual" and not 350 <= days <= 380:
                continue
            if want == "quarterly" and not 80 <= days <= 100:
                continue
        out.setdefault(fact.period_end, (fact, filing))
    return out


def _fact_val(fact: ReportedFact, filing: Filing) -> dict:
    return ok(
        money(fact.value) or "",
        SEC_SOURCE,
        iso(fact.retrieved_at),
    ) | {
        "tag": f"{fact.taxonomy}:{fact.tag}",
        "filing_url": filing.url,
        "accession": filing.accession,
    }


# -------------------------------------------------------------- statements
STATEMENT_LINES: list[
    tuple[str, str, str, list[str], Literal["annual", "quarterly", "instant"]]
] = [
    # Income statement
    (
        "revenue",
        "Revenue",
        "income",
        [
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet",
        ],
        "duration",
    ),
    (
        "cost_of_revenue",
        "Cost of revenue",
        "income",
        [
            "CostOfRevenue",
            "CostOfGoodsAndServicesSold",
            "CostOfSales",
            "CostOfGoodsSold",
        ],
        "duration",
    ),
    ("gross_profit", "Gross profit", "income", ["GrossProfit"], "duration"),
    (
        "rd",
        "Research and development",
        "income",
        ["ResearchAndDevelopmentExpense"],
        "duration",
    ),
    (
        "sga",
        "Selling, general and administrative",
        "income",
        ["SellingGeneralAndAdministrativeExpense"],
        "duration",
    ),
    (
        "operating_income",
        "Operating income",
        "income",
        ["OperatingIncomeLoss"],
        "duration",
    ),
    (
        "interest_expense",
        "Interest expense",
        "income",
        ["InterestExpense", "InterestExpenseNonoperating"],
        "duration",
    ),
    (
        "pretax",
        "Pre-tax income",
        "income",
        [
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
        ],
        "duration",
    ),
    ("tax", "Income tax", "income", ["IncomeTaxExpenseBenefit"], "duration"),
    (
        "net_income",
        "Net income",
        "income",
        [
            "NetIncomeLoss",
            "ProfitLoss",
            "NetIncomeLossAvailableToCommonStockholdersBasic",
        ],
        "duration",
    ),
    (
        "eps_diluted",
        "EPS (diluted)",
        "income",
        ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"],
        "duration",
    ),
    (
        "shares_diluted",
        "Shares, diluted (weighted)",
        "income",
        ["WeightedAverageNumberOfDilutedSharesOutstanding"],
        "duration",
    ),
    # Cash flow
    (
        "da",
        "Depreciation and amortisation",
        "cashflow",
        [
            "DepreciationDepletionAndAmortization",
            "DepreciationAmortizationAndAccretionNet",
            "DepreciationAndAmortization",
            "Depreciation",
        ],
        "duration",
    ),
    (
        "cfo",
        "Operating cash flow",
        "cashflow",
        ["NetCashProvidedByUsedInOperatingActivities"],
        "duration",
    ),
    (
        "capex",
        "Capital expenditure",
        "cashflow",
        [
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "PaymentsToAcquireProductiveAssets",
            "PropertyPlantAndEquipmentAdditions",
            "PaymentsForCapitalImprovements",
            "PaymentsToAcquireAndDevelopRealEstate",
        ],
        "duration",
    ),
    (
        "cfi",
        "Investing cash flow",
        "cashflow",
        ["NetCashProvidedByUsedInInvestingActivities"],
        "duration",
    ),
    (
        "cff",
        "Financing cash flow",
        "cashflow",
        ["NetCashProvidedByUsedInFinancingActivities"],
        "duration",
    ),
    (
        "dividends",
        "Dividends paid",
        "cashflow",
        ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
        "duration",
    ),
    (
        "buybacks",
        "Share buybacks",
        "cashflow",
        ["PaymentsForRepurchaseOfCommonStock"],
        "duration",
    ),
    # Balance sheet
    (
        "cash",
        "Cash and equivalents",
        "balance",
        ["CashAndCashEquivalentsAtCarryingValue", "CashAndDueFromBanks"],
        "instant",
    ),
    (
        "sti",
        "Short-term investments",
        "balance",
        ["MarketableSecuritiesCurrent", "ShortTermInvestments"],
        "instant",
    ),
    (
        "receivables",
        "Receivables",
        "balance",
        ["AccountsReceivableNetCurrent"],
        "instant",
    ),
    ("inventory", "Inventory", "balance", ["InventoryNet"], "instant"),
    ("current_assets", "Current assets", "balance", ["AssetsCurrent"], "instant"),
    (
        "ppe_net",
        "Property, plant and equipment, net",
        "balance",
        ["PropertyPlantAndEquipmentNet"],
        "instant",
    ),
    ("goodwill", "Goodwill", "balance", ["Goodwill"], "instant"),
    ("assets", "Total assets", "balance", ["Assets"], "instant"),
    (
        "payables",
        "Accounts payable",
        "balance",
        ["AccountsPayableCurrent"],
        "instant",
    ),
    (
        "current_liabilities",
        "Current liabilities",
        "balance",
        ["LiabilitiesCurrent"],
        "instant",
    ),
    (
        "debt_noncurrent",
        "Long-term debt, non-current",
        "balance",
        ["LongTermDebtNoncurrent", "LongTermDebt"],
        "instant",
    ),
    ("liabilities", "Total liabilities", "balance", ["Liabilities"], "instant"),
    (
        "equity",
        "Stockholders' equity",
        "balance",
        [
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ],
        "instant",
    ),
]

# Derived lines fill only where the filing reports no value, from two lines of the same
# period. Each cites its inputs' filings and is tagged derived:.
# (key, label, statement, minuend, sign, subtrahend-or-addend)
DERIVED_LINES: list[tuple[str, str, str, str, str, str]] = [
    (
        "gross_profit",
        "Gross profit (derived)",
        "income",
        "revenue",
        "-",
        "cost_of_revenue",
    ),
    ("ebitda", "EBITDA (derived)", "income", "operating_income", "+", "da"),
    ("free_cash_flow", "Free cash flow (derived)", "cashflow", "cfo", "-", "capex"),
]


_LINE_KEYS = {k for k, *_ in STATEMENT_LINES}


def _statement_cells(
    session: Session, cik: str, period: Literal["annual", "quarterly"], years: int
) -> tuple[list[str], dict[str, dict[str, dict]], str | None]:
    """Periods (newest first) and cells[line_key][period] for one cik."""
    want_kind = period
    # Period ends come from duration facts of the chosen kind.
    duration_periods: set[dt.date] = set()
    per_line: dict[str, dict[dt.date, tuple[ReportedFact, Filing]]] = {}
    for key, _label, _stmt, tags, kind in STATEMENT_LINES:
        found: dict[dt.date, tuple[ReportedFact, Filing]] = {}
        # Merge candidate tags period by period: a filer can switch tags over time
        # (AAPL: "Revenues" early, a newer tag later). Earlier tags keep priority.
        for tag in tags:
            want = "instant" if kind == "instant" else want_kind
            for end, pair in _latest_by_period(session, cik, tag, want).items():
                found.setdefault(end, pair)
        per_line[key] = found
        if kind == "duration":
            duration_periods.update(found.keys())
    limit = years if period == "annual" else years * 4
    periods_desc = sorted(duration_periods, reverse=True)[:limit]
    period_keys = [p.isoformat() for p in periods_desc]

    cells: dict[str, dict[str, dict]] = {}
    as_of_values: list[str | None] = []
    for key, _label, _stmt, _tags, _kind in STATEMENT_LINES:
        row: dict[str, dict] = {}
        for end in periods_desc:
            pair = per_line[key].get(end)
            if pair is None:
                row[end.isoformat()] = miss("not reported for this period", SEC_SOURCE)
            else:
                cell = _fact_val(*pair)
                as_of_values.append(cell["as_of"])
                row[end.isoformat()] = cell
        cells[key] = row

    # Derived lines: where nothing is reported, combine two lines of one period.
    # Both inputs must be present; otherwise the cell says what is missing.
    for key, _label, _stmt, left, sign, right in DERIVED_LINES:
        row: dict[str, dict] = {}
        for end in periods_desc:
            iso = end.isoformat()
            reported = cells.get(key, {}).get(iso)
            if reported is not None and reported["status"] == "ok":
                row[iso] = reported
                continue
            a_cell, b_cell = cells[left][iso], cells[right][iso]
            if a_cell["status"] != "ok" or b_cell["status"] != "ok":
                missing = left if a_cell["status"] != "ok" else right
                row[iso] = miss(f"missing {missing.replace('_', ' ')}")
                continue
            a_val, b_val = Decimal(a_cell["value"]), Decimal(b_cell["value"])
            value = a_val - b_val if sign == "-" else a_val + b_val
            row[iso] = ok(
                money(value) or "",
                SEC_SOURCE,
                _max_iso(a_cell["as_of"], b_cell["as_of"]),
            ) | {
                "tag": f"derived:{key}",
                "filing_url": a_cell["filing_url"],
                "accession": a_cell["accession"],
                "derived": (
                    f"{a_cell['tag']} ({a_cell['accession']}) {sign} {b_cell['tag']} "
                    f"({b_cell['accession']})"
                ),
            }
            as_of_values.append(row[iso]["as_of"])
        cells[key] = row
    return period_keys, cells, _max_iso(*as_of_values)


def _lines(
    cells: dict[str, dict[str, dict]], periods: list[str], only: str | None
) -> list[dict]:
    out = []
    labels = {k: (k_label, stmt) for k, k_label, stmt, *_ in STATEMENT_LINES}
    for key, label, stmt, *_ in DERIVED_LINES:
        labels[key] = (label, stmt)
    for key, (label, stmt) in labels.items():
        if only and only != "all" and stmt != only:
            continue
        out.append(
            {
                "key": key,
                "label": label,
                "statement": stmt,
                "cells": {
                    p: cells[key].get(p, miss("not reported for this period"))
                    for p in periods
                },
            }
        )
    return out


def _annotate_restatements(
    cells: dict[str, dict[str, dict]],
    period: Literal["annual", "quarterly"],
    found: list[sec_restatements.Restatement],
) -> None:
    """Attach ``restatement`` to cells whose shown value was revised by that filing."""
    index = sec_restatements.index_for_cells(found)
    kinds = {k: kind for k, _l, _s, _t, kind in STATEMENT_LINES}
    for key, row in cells.items():
        want = "instant" if kinds.get(key) == "instant" else period
        for end, cell in row.items():
            if cell.get("status") != "ok" or "accession" not in cell:
                continue
            tag = str(cell.get("tag", "")).split(":", 1)[-1]
            hit = index.get((tag, dt.date.fromisoformat(end), want, cell["accession"]))
            if hit is not None:
                cell["restatement"] = hit.cell_dict()


class Statements(BaseModel):
    status: str
    reason: str | None = None
    periods: list[str]
    lines: list[dict[str, Any]]
    unit: str
    currency: str
    form: str
    as_of: str | None
    flags: list[str] = []


@router.get("/{instrument_id}/statements", response_model=Statements)
def statements(
    instrument_id: int,
    session: SessionDep,
    period: Literal["annual", "quarterly"] = "annual",
    statements: Literal["all", "income", "balance", "cashflow"] = "all",
    years: int = Query(5, ge=1, le=10),
) -> dict:
    _instrument(session, instrument_id)
    empty = {
        "periods": [],
        "lines": [],
        "unit": "USD",
        "currency": "USD",
        "form": "10-K/10-Q",
    }
    if (problem := _sec_problem()) is not None:
        return _envelope("unavailable", problem, **empty, as_of=None, flags=[]) | {
            "lines": []
        }
    # Load this company's SEC facts now if a search just created it.
    loaded = ondemand.ensure("facts", instrument_id)
    cik, problem = _cik(session, instrument_id)
    if cik is None:
        return _envelope("unavailable", problem, **empty, as_of=None, flags=[])
    if _is_non_us(session, cik):
        return _envelope("unavailable", NON_US, **empty, as_of=None, flags=[NON_US])
    periods, cells, as_of = _statement_cells(session, cik, period, years)
    if periods:
        _annotate_restatements(cells, period, sec_restatements.load(session, cik))
    if not periods:
        return _envelope(
            "unavailable",
            loaded.reason or "no SEC facts stored for this instrument",
            **empty,
            as_of=None,
            flags=[],
        )
    return _envelope(
        "ok",
        periods=periods,
        lines=_lines(cells, periods, statements),
        unit="USD",
        currency="USD",
        form="10-K/10-Q",
        as_of=as_of,
        flags=[],
    )


# ------------------------------------------------------------ restatements
class RestatementsBody(BaseModel):
    status: str
    reason: str | None = None
    items: list[dict[str, Any]]
    total: int
    material_count: int
    as_of: str | None = None
    source: str = SEC_SOURCE


@router.get("/{instrument_id}/restatements", response_model=RestatementsBody)
def restatements(
    instrument_id: int,
    session: SessionDep,
    material_only: bool = False,
) -> dict:
    """Filing-over-filing XBRL revisions of the same fact (#748)."""
    _instrument(session, instrument_id)
    empty: dict[str, Any] = {"items": [], "total": 0, "material_count": 0}
    if (problem := _sec_problem()) is not None:
        return _envelope("unavailable", problem, **empty, as_of=None)
    cik, problem = _cik(session, instrument_id)
    if cik is None:
        return _envelope("unavailable", problem, **empty, as_of=None)
    if _is_non_us(session, cik):
        return _envelope("unavailable", NON_US, **empty, as_of=None)
    if not sec_restatements.has_sec_facts(session, cik):
        return _envelope(
            "unavailable",
            "no SEC facts stored for this instrument",
            **empty,
            as_of=None,
        )
    found = sec_restatements.load(session, cik)
    material = [r for r in found if r.material]
    items = [r.as_dict() for r in (material if material_only else found)]
    return _envelope(
        "ok",
        items=items,
        total=len(found),
        material_count=len(material),
        as_of=_max_iso(*(i["as_of"] for i in items)),
    )


# ----------------------------------------------------------------- ratios
RATIOS: list[tuple[str, str, str, str, str]] = [
    # key, label, format, numerator line, denominator line; format pct = percent points
    ("gross_margin", "Gross margin", "pct", "gross_profit", "revenue"),
    ("operating_margin", "Operating margin", "pct", "operating_income", "revenue"),
    ("net_margin", "Net margin", "pct", "net_income", "revenue"),
    ("fcf_margin", "FCF margin", "pct", "free_cash_flow", "revenue"),
    ("roe", "Return on equity", "pct", "net_income", "equity"),
    ("current_ratio", "Current ratio", "x", "current_assets", "current_liabilities"),
    ("debt_to_equity", "Liabilities / equity", "x", "liabilities", "equity"),
]


class Ratios(BaseModel):
    status: str
    reason: str | None = None
    rows: list[dict[str, Any]]
    flags: list[str]
    as_of: str | None
    period: str | None = None


@router.get("/{instrument_id}/ratios", response_model=Ratios)
def ratios(instrument_id: int, session: SessionDep) -> dict:
    _instrument(session, instrument_id)
    if (problem := _sec_problem()) is not None:
        return _envelope("unavailable", problem, rows=[], flags=[], as_of=None)
    cik, problem = _cik(session, instrument_id)
    if cik is None:
        return _envelope("unavailable", problem, rows=[], flags=[], as_of=None)
    if _is_non_us(session, cik):
        return _envelope("unavailable", NON_US, rows=[], flags=[NON_US], as_of=None)
    periods, cells, _ = _statement_cells(session, cik, "annual", 1)
    if not periods:
        return _envelope(
            "unavailable",
            "no SEC facts stored for this instrument",
            rows=[],
            flags=[],
            as_of=None,
        )
    latest = periods[0]
    value_of = {k: cells[k][latest] for k in cells}
    rows = []
    as_of_values: list[str | None] = []
    for key, label, fmt, num_key, den_key in RATIOS:
        # The denominator key 'revenue' and 'equity' etc. are lines in ``cells``.
        num = value_of.get(num_key) or miss("line not defined")
        den = value_of.get(den_key) or miss("line not defined")
        if num["status"] != "ok" or den["status"] != "ok":
            missing = ", ".join(
                name
                for name, c in ((num_key, num), (den_key, den))
                if c["status"] != "ok"
            )
            rows.append(
                {
                    "key": key,
                    "label": label,
                    "format": fmt,
                    "value": miss(f"missing {missing}"),
                }
            )
            continue
        d = Decimal(den["value"])
        if d == 0:
            rows.append(
                {
                    "key": key,
                    "label": label,
                    "format": fmt,
                    "value": miss("zero denominator"),
                }
            )
            continue
        with localcontext() as ctx:
            ctx.prec = 40
            ratio = Decimal(num["value"]) / d
        scaled = ratio * 100 if fmt == "pct" else ratio
        quant = DEC4 if fmt == "pct" else DEC6
        as_of = _max_iso(num["as_of"], den["as_of"])
        as_of_values.append(as_of)
        rows.append(
            {
                "key": key,
                "label": label,
                "format": fmt,
                "value": ok(
                    str(scaled.quantize(quant)), "derived from " + SEC_SOURCE, as_of
                ),
            }
        )
    return _envelope(
        "ok", rows=rows, flags=[], as_of=_max_iso(*as_of_values), period=latest
    )


# ------------------------------------------------------- ownership summary
@router.get("/{instrument_id}/ownership/summary")
def ownership_summary(instrument_id: int, session: SessionDep) -> dict:
    _instrument(session, instrument_id)
    if (problem := _sec_problem()) is not None:
        return _envelope("unavailable", problem, rows=[], as_of=None)
    cik, problem = _cik(session, instrument_id)
    if cik is None:
        return _envelope("unavailable", problem, rows=[], as_of=None)
    shares_out = _shares_outstanding(session, cik)
    cusip = _identifier(session, instrument_id, "cusip")
    holdings = _latest_13f_per_filer(session, cusip) if cusip else []
    rows: list[dict] = [
        {
            "key": "shares_outstanding",
            "label": "Shares outstanding",
            "value": shares_out,
        }
    ]
    if not cusip:
        inst_shares = miss("no CUSIP identifier stored")
    elif not holdings:
        inst_shares = miss("no 13F holdings stored for this CUSIP", SEC_13F)
    else:
        total = sum((h.shares for h, _f in holdings), Decimal(0))
        as_of = max(iso(h.retrieved_at) or "" for h, _f in holdings)
        inst_shares = ok(str(total), SEC_13F, as_of)
    rows.append(
        {
            "key": "institutional_shares",
            "label": "Institutional shares (latest 13F per filer)",
            "value": inst_shares,
        }
    )
    if (
        inst_shares["status"] == "ok"
        and shares_out["status"] == "ok"
        and Decimal(shares_out["value"]) > 0
    ):
        pct = Decimal(inst_shares["value"]) / Decimal(shares_out["value"]) * 100
        rows.append(
            {
                "key": "institutional_pct",
                "label": "Institutional ownership (% of shares outstanding)",
                "value": ok(
                    str(pct.quantize(DEC4)),
                    "derived from " + SEC_13F + " and " + SEC_SOURCE,
                    _max_iso(inst_shares["as_of"], shares_out["as_of"]),
                ),
            }
        )
    else:
        rows.append(
            {
                "key": "institutional_pct",
                "label": "Institutional ownership (% of shares outstanding)",
                "value": miss("needs institutional shares and shares outstanding"),
            }
        )
    rows.append(
        {
            "key": "insider_shares",
            "label": "Insider shares (latest Form 4 per filer)",
            "value": miss("not computed by this release; see /insiders"),
        }
    )
    as_of_values = [r["value"].get("as_of") for r in rows]
    return _envelope("ok", rows=rows, as_of=_max_iso(*as_of_values))


def _shares_outstanding(session: Session, cik: str) -> dict:
    pairs = _facts(session, cik, "EntityCommonStockSharesOutstanding")
    for fact, filing in pairs:
        if fact.taxonomy == "dei":
            return _fact_val(fact, filing)
    return miss("no shares-outstanding fact stored", SEC_SOURCE)


# ------------------------------------------------------------- holders (13F)
_QUARTER_RE = re.compile(r"^(\d{4})Q([1-4])$")


def _quarter_end(label: str) -> dt.date:
    m = _QUARTER_RE.match(label)
    assert m is not None
    year, q = int(m.group(1)), int(m.group(2))
    return {
        1: dt.date(year, 3, 31),
        2: dt.date(year, 6, 30),
        3: dt.date(year, 9, 30),
        4: dt.date(year, 12, 31),
    }[q]


def _prev_quarter_end(end: dt.date) -> dt.date:
    if end.month == 3:
        return dt.date(end.year - 1, 12, 31)
    return dt.date(end.year, end.month - 3, {6: 30, 9: 30, 12: 31}[end.month])


def _latest_13f_per_filer(
    session: Session, cusip: str, at: dt.date | None = None
) -> list[tuple[Holding13F, Filing | None]]:
    """Latest 13F row per filer (or as of a quarter end), excluding put/call rows."""
    stmt = select(Holding13F).where(
        Holding13F.cusip == cusip, Holding13F.put_call.is_(None)
    )
    if at is not None:
        stmt = stmt.where(Holding13F.period_end == at)
    rows = session.scalars(
        stmt.order_by(Holding13F.period_end.desc(), Holding13F.id.desc())
    ).all()
    seen: dict[str, Holding13F] = {}
    for r in rows:
        if at is None:
            seen.setdefault(r.filer_cik, r)
        else:
            seen.setdefault(r.filer_cik, r)
    out = []
    for r in seen.values():
        filing = session.get(Filing, r.filing_id) if r.filing_id else None
        out.append((r, filing))
    return out


class Holders(BaseModel):
    status: str
    reason: str | None = None
    rows: list[dict[str, Any]]
    quarter: str | None
    as_of: str | None


@router.get("/{instrument_id}/holders", response_model=Holders)
def holders(
    instrument_id: int,
    session: SessionDep,
    quarter: str | None = Query(None, pattern=r"^\d{4}Q[1-4]$"),
    limit: int = Query(25, ge=1, le=200),
) -> dict:
    _instrument(session, instrument_id)
    if _sec_problem() is None:
        # Load Form 4 and 13F for a company a search just created (no background job).
        ondemand.ensure("ownership", instrument_id)
        session.expire_all()
    cusip = _identifier(session, instrument_id, "cusip")
    if (problem := _sec_problem()) is not None:
        return _envelope("unavailable", problem, rows=[], quarter=quarter, as_of=None)
    if cusip is None:
        return _envelope(
            "unavailable",
            "no CUSIP identifier stored for this instrument",
            rows=[],
            quarter=quarter,
            as_of=None,
        )
    if quarter is None:
        latest = session.scalar(
            select(Holding13F.period_end)
            .where(Holding13F.cusip == cusip, Holding13F.put_call.is_(None))
            .order_by(Holding13F.period_end.desc())
            .limit(1)
        )
        if latest is None:
            return _envelope(
                "unavailable",
                "no 13F holdings stored for this CUSIP",
                rows=[],
                quarter=None,
                as_of=None,
            )
        quarter_end = latest
        quarter = f"{latest.year}Q{(latest.month - 1) // 3 + 1}"
    else:
        quarter_end = _quarter_end(quarter)
    current = _latest_13f_per_filer(session, cusip, quarter_end)
    if not current:
        return _envelope(
            "unavailable",
            f"no 13F holdings stored for {quarter}",
            rows=[],
            quarter=quarter,
            as_of=None,
        )
    prior = {
        r.filer_cik: r
        for r, _f in _latest_13f_per_filer(
            session, cusip, _prev_quarter_end(quarter_end)
        )
    }
    shares_out = _shares_outstanding(
        session, (_identifier(session, instrument_id, "cik") or "").zfill(10)
    )
    current.sort(key=lambda pair: pair[0].shares, reverse=True)
    rows = []
    for h, filing in current[:limit]:
        src = SEC_13F
        as_of = iso(h.retrieved_at)
        if h.filer_name:
            name = ok(h.filer_name, src, as_of)
        else:
            name = miss("filer name not stored", src, as_of)
        pct = (
            ok(
                str((h.shares / Decimal(shares_out["value"]) * 100).quantize(DEC4)),
                src,
                as_of,
            )
            if shares_out["status"] == "ok" and Decimal(shares_out["value"]) > 0
            else miss("shares outstanding not available", src, as_of)
        )
        prev = prior.get(h.filer_cik)
        if prev is None:
            chg_shares = miss("no prior-quarter 13F row for this filer", src, as_of)
            chg_pct = miss("no prior-quarter 13F row for this filer", src, as_of)
        else:
            delta = h.shares - prev.shares
            chg_shares = ok(str(delta), src, as_of)
            chg_pct = (
                ok(str((delta / prev.shares * 100).quantize(DEC4)), src, as_of)
                if prev.shares > 0
                else miss("prior-quarter shares were zero", src, as_of)
            )
        rows.append(
            {
                "filer_name": name,
                "shares": ok(str(h.shares), src, as_of),
                "pct_outstanding": pct,
                "value_usd": ok(money(h.value) or "", src, as_of),
                "chg_shares": chg_shares,
                "chg_pct": chg_pct,
                "filed_at": ok(iso(filing.filed_date) or "", src, as_of)
                if filing
                else miss("no filing linked", src, as_of),
                "filing_url": filing.url if filing else None,
            }
        )
    return _envelope(
        "ok",
        rows=rows,
        quarter=quarter,
        as_of=_max_iso(*[iso(h.retrieved_at) for h, _f in current]),
    )


# --------------------------------------------------------------- insiders
_LOOKBACK_RE = re.compile(r"^(\d{1,2})([MY])$")


def _lookback_start(lookback: str, today: dt.date) -> dt.date:
    m = _LOOKBACK_RE.match(lookback)
    if m is None:
        raise HTTPException(
            status_code=422, detail={"code": "bad_lookback", "what": lookback}
        )
    months = int(m.group(1)) * (12 if m.group(2) == "Y" else 1)
    year, month = divmod(today.month - 1 - months, 12)
    return dt.date(today.year + year, month + 1, min(today.day, 28))


class Insiders(BaseModel):
    status: str
    reason: str | None = None
    rows: list[dict[str, Any]]
    as_of: str | None


@router.get("/{instrument_id}/insiders", response_model=Insiders)
def insiders(
    instrument_id: int,
    session: SessionDep,
    lookback: str = Query("6M", pattern=r"^\d{1,2}[MY]$"),
    kind: Literal["all", "buy", "sell"] = "all",
) -> dict:
    _instrument(session, instrument_id)
    if (problem := _sec_problem()) is not None:
        return _envelope("unavailable", problem, rows=[], as_of=None)
    ondemand.ensure("ownership", instrument_id)
    session.expire_all()
    cik, problem = _cik(session, instrument_id)
    if cik is None:
        return _envelope("unavailable", problem, rows=[], as_of=None)
    since = _lookback_start(lookback, dt.date.today())
    issuer_rows = session.scalars(
        select(InsiderTx).where(InsiderTx.issuer_cik == cik)
    ).all()
    if not issuer_rows:
        return _envelope(
            "unavailable",
            "no Form 4 transactions stored for this issuer",
            rows=[],
            as_of=None,
        )
    codes = {"buy": {"P"}, "sell": {"S"}}
    selected = [
        t
        for t in issuer_rows
        if t.tx_date >= since and (kind == "all" or t.code in codes[kind])
    ]
    selected.sort(key=lambda t: (t.tx_date, t.id), reverse=True)
    acc_urls = (
        dict(
            session.execute(
                select(Filing.accession, Filing.url).where(
                    Filing.accession.in_({t.accession for t in selected})
                )
            ).all()
        )
        if selected
        else {}
    )
    rows = []
    for t in selected[:200]:
        src = SEC_FORM4
        as_of = iso(t.retrieved_at)
        rows.append(
            {
                "tx_date": ok(iso(t.tx_date) or "", src, as_of),
                "name": ok(t.filer_name, src, as_of)
                if t.filer_name
                else miss("filer name not stored", src, as_of),
                "role": miss("role is not stored in fin.insider_tx", src, as_of),
                "code": ok(t.code, src, as_of),
                "shares": ok(str(t.shares), src, as_of),
                "price": ok(str(t.price), src, as_of)
                if t.price is not None
                else miss("price not reported", src, as_of),
                "owned_after": ok(str(t.owned_after), src, as_of)
                if t.owned_after is not None
                else miss("owned-after not reported", src, as_of),
                "filing_url": acc_urls.get(t.accession),
            }
        )
    return _envelope(
        "ok", rows=rows, as_of=_max_iso(*[iso(t.retrieved_at) for t in selected])
    )


# ------------------------------------------------------------------ filings
FILING_FORMS = ("10-K", "10-Q", "8-K")


@router.get("/{instrument_id}/filings")
def filings(
    instrument_id: int,
    session: SessionDep,
    form: str | None = Query(None, pattern=r"^(10-K|10-Q|8-K)$"),
    limit: int = Query(100, ge=1, le=300),
) -> dict:
    """Stored 10-K, 10-Q and 8-K filings (including amendments) with EDGAR links."""
    _instrument(session, instrument_id)
    cik, problem = _cik(session, instrument_id)
    if cik is None:
        return _envelope("unavailable", problem, rows=[], as_of=None)
    forms = (form,) if form else FILING_FORMS
    names = [*forms, *[f"{f}/A" for f in forms]]
    rows = session.scalars(
        select(Filing)
        .where(Filing.cik == cik, or_(*[Filing.form == n for n in names]))
        .order_by(Filing.filed_date.desc(), Filing.id.desc())
        .limit(limit)
    ).all()
    if not rows:
        return _envelope(
            "unavailable",
            "no 10-K, 10-Q or 8-K filings stored for this issuer",
            rows=[],
            as_of=None,
        )
    src = "SEC EDGAR"
    summaries = _diff_summaries(session, [f.id for f in rows])
    out = []
    for f in rows:
        as_of = iso(f.retrieved_at)
        row = {
            "form": ok(f.form, src, as_of),
            "filed": ok(iso(f.filed_date) or "", src, as_of),
            "period_end": ok(iso(f.period_end) or "", src, as_of)
            if f.period_end
            else miss("period not stored", src, as_of),
            "accession": ok(f.accession, src, as_of),
            "filing_url": f.url,
        }
        if f.id in summaries:
            row["diff_summary"] = summaries[f.id]
        out.append(row)
    return _envelope(
        "ok", rows=out, as_of=_max_iso(*[iso(f.retrieved_at) for f in rows])
    )


# ------------------------------------------------- filing section diffs (#748)
DIFF_SOURCE = "SEC EDGAR filing text (paragraph diff)"


def _diff_summaries(session: Session, filing_ids: list[int]) -> dict[int, dict]:
    """``{filing_id: {section: {added_count, removed_count, unchanged_count}}}``."""
    if not filing_ids:
        return {}
    out: dict[int, dict] = {}
    for d in session.scalars(
        select(FilingSectionDiff).where(FilingSectionDiff.filing_id.in_(filing_ids))
    ):
        out.setdefault(d.filing_id, {})[d.section] = {
            "added_count": d.added_count,
            "removed_count": d.removed_count,
            "unchanged_count": d.unchanged_count,
        }
    return out


def _diff_dict(d: FilingSectionDiff, filing: Filing, prior: Filing, full: bool) -> dict:
    out: dict[str, Any] = {
        "section": d.section,
        "accession": filing.accession,
        "form": filing.form,
        "filed": iso(filing.filed_date),
        "prior_accession": prior.accession,
        "prior_form": prior.form,
        "prior_filed": iso(prior.filed_date),
        "added_count": d.added_count,
        "removed_count": d.removed_count,
        "unchanged_count": d.unchanged_count,
        "source": DIFF_SOURCE,
        "as_of": iso(d.retrieved_at),
    }
    if full:
        out.update(added=d.added, removed=d.removed, hunks=d.hunks)
    return out


@router.get("/{instrument_id}/filing-diffs")
def filing_diffs(
    instrument_id: int,
    session: SessionDep,
    section: str | None = Query(None, pattern=r"^(risk_factors|mdna)$"),
    limit: int = Query(20, ge=1, le=100),
) -> dict:
    """Recent paragraph-level changes in Item 1A and MD&A between filings (counts)."""
    _instrument(session, instrument_id)
    cik, problem = _cik(session, instrument_id)
    if cik is None:
        return _envelope("unavailable", problem, rows=[], as_of=None)
    prior = aliased(Filing)
    stmt = (
        select(FilingSectionDiff, Filing, prior)
        .join(Filing, Filing.id == FilingSectionDiff.filing_id)
        .join(prior, prior.id == FilingSectionDiff.prior_filing_id)
        .where(Filing.cik == cik)
        .order_by(Filing.filed_date.desc(), Filing.id.desc(), FilingSectionDiff.section)
        .limit(limit)
    )
    if section:
        stmt = stmt.where(FilingSectionDiff.section == section)
    found = session.execute(stmt).all()
    if not found:
        return _envelope(
            "unavailable",
            "no filing section diffs stored for this issuer",
            rows=[],
            as_of=None,
        )
    rows = [_diff_dict(d, f, p, full=False) for d, f, p in found]
    return _envelope("ok", rows=rows, as_of=_max_iso(*[r["as_of"] for r in rows]))


@router.get("/{instrument_id}/filings/{accession}/diff")
def filing_diff(
    instrument_id: int,
    accession: str,
    session: SessionDep,
) -> dict:
    """Full paragraph diff (added, removed, hunks) of one filing against its prior."""
    _instrument(session, instrument_id)
    cik, problem = _cik(session, instrument_id)
    if cik is None:
        return _envelope("unavailable", problem, sections=[], as_of=None)
    prior = aliased(Filing)
    found = session.execute(
        select(FilingSectionDiff, Filing, prior)
        .join(Filing, Filing.id == FilingSectionDiff.filing_id)
        .join(prior, prior.id == FilingSectionDiff.prior_filing_id)
        .where(Filing.cik == cik, Filing.accession == accession)
        .order_by(FilingSectionDiff.section)
    ).all()
    if not found:
        return _envelope(
            "unavailable",
            f"no section diff stored for filing {accession}",
            sections=[],
            as_of=None,
        )
    sections = [_diff_dict(d, f, p, full=True) for d, f, p in found]
    return _envelope(
        "ok", sections=sections, as_of=_max_iso(*[s["as_of"] for s in sections])
    )


# ------------------------------------------------------------ short interest
class ShortInterest(BaseModel):
    status: str
    reason: str | None = None
    short_interest: dict[str, Any]
    pct_float: dict[str, Any]
    days_to_cover: dict[str, Any]
    settlement_date: str | None
    as_of: str | None


@router.get("/{instrument_id}/short", response_model=ShortInterest)
def short_interest(instrument_id: int, session: SessionDep) -> dict:
    _instrument(session, instrument_id)
    row = session.scalars(
        select(ShortRow)
        .where(ShortRow.instrument_id == instrument_id)
        .order_by(ShortRow.settlement_date.desc(), ShortRow.id.desc())
        .limit(1)
    ).first()
    if row is None:
        none = miss("no short-interest rows stored for this instrument")
        return _envelope(
            "unavailable",
            "no short-interest rows stored for this instrument",
            short_interest=none,
            pct_float=none,
            days_to_cover=none,
            settlement_date=None,
            as_of=None,
        )
    as_of = iso(row.retrieved_at)
    if row.source.upper().startswith("FINRA"):
        # FINRA rows stay unavailable until the terms decision (#86) is taken.
        si = miss(FINRA_TERMS_REASON, row.source, as_of)
        dtc = miss(FINRA_TERMS_REASON, row.source, as_of)
    else:
        si = ok(str(row.short_interest), row.source, as_of)
        dtc = (
            ok(str(row.days_to_cover), row.source, as_of)
            if row.days_to_cover is not None
            else miss("days to cover not reported", row.source, as_of)
        )
    pct = miss("float shares not stored", row.source, as_of)
    return _envelope(
        "ok",
        short_interest=si,
        pct_float=pct,
        days_to_cover=dtc,
        settlement_date=iso(row.settlement_date),
        as_of=as_of,
    )
