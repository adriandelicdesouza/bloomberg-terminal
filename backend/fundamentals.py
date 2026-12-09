"""Financial statements and ratios from SEC company facts (#28).

Statements are the annual (10-K, full fiscal year) us-gaap values: income statement and
cash
flow items are 330-380 day durations; balance-sheet items are the values at each fiscal
year end.
Every figure keeps its fiscal-year end date. Amounts are in the filing currency (USD for
us-gaap
filers); per-share amounts are USD/share.

METRICS lists each ratio with its formula and unit; ratios() computes them from the
statements
and, for the market multiples, from a price and share count. A ratio whose inputs are
missing
is None, never zero.
"""

from __future__ import annotations

from datetime import date

# (key, label, candidate us-gaap concepts in priority order, kind: "duration" |
# "instant", unit)
STATEMENTS = {
    "income": [
        (
            "revenue",
            "Revenue",
            [
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "Revenues",
                "SalesRevenueNet",
                "SalesRevenueGoodsNet",
            ],
            "duration",
            "USD",
        ),
        (
            "cost_of_revenue",
            "Cost of revenue",
            ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"],
            "duration",
            "USD",
        ),
        ("gross_profit", "Gross profit", ["GrossProfit"], "duration", "USD"),
        (
            "operating_expenses",
            "Operating expenses",
            ["OperatingExpenses"],
            "duration",
            "USD",
        ),
        (
            "operating_income",
            "Operating income (EBIT)",
            ["OperatingIncomeLoss"],
            "duration",
            "USD",
        ),
        (
            "interest_expense",
            "Interest expense",
            ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"],
            "duration",
            "USD",
        ),
        (
            "pretax_income",
            "Pretax income",
            [
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
                "IncomeLossFromContinuingOperationsBeforeIncomeTaxes",
            ],
            "duration",
            "USD",
        ),
        ("income_tax", "Income tax", ["IncomeTaxExpenseBenefit"], "duration", "USD"),
        (
            "net_income",
            "Net income",
            ["NetIncomeLoss", "ProfitLoss"],
            "duration",
            "USD",
        ),
        (
            "eps_diluted",
            "Diluted EPS",
            ["EarningsPerShareDiluted"],
            "duration",
            "USD/shares",
        ),
        (
            "shares_diluted",
            "Diluted shares",
            ["WeightedAverageNumberOfDilutedSharesOutstanding"],
            "duration",
            "shares",
        ),
    ],
    "balance": [
        (
            "cash",
            "Cash and equivalents",
            [
                "CashAndCashEquivalentsAtCarryingValue",
                "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
            ],
            "instant",
            "USD",
        ),
        (
            "short_term_investments",
            "Short-term investments",
            [
                "ShortTermInvestments",
                "MarketableSecuritiesCurrent",
                "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
            ],
            "instant",
            "USD",
        ),
        (
            "receivables",
            "Receivables",
            ["AccountsReceivableNetCurrent"],
            "instant",
            "USD",
        ),
        ("inventory", "Inventory", ["InventoryNet"], "instant", "USD"),
        ("current_assets", "Current assets", ["AssetsCurrent"], "instant", "USD"),
        ("total_assets", "Total assets", ["Assets"], "instant", "USD"),
        (
            "current_liabilities",
            "Current liabilities",
            ["LiabilitiesCurrent"],
            "instant",
            "USD",
        ),
        (
            "long_term_debt",
            "Long-term debt",
            ["LongTermDebtNoncurrent", "LongTermDebt"],
            "instant",
            "USD",
        ),
        (
            "short_term_debt",
            "Short-term debt",
            ["LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings"],
            "instant",
            "USD",
        ),
        ("total_liabilities", "Total liabilities", ["Liabilities"], "instant", "USD"),
        (
            "equity",
            "Shareholders' equity",
            [
                "StockholdersEquity",
                "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
            ],
            "instant",
            "USD",
        ),
    ],
    "cashflow": [
        (
            "operating_cash_flow",
            "Operating cash flow",
            ["NetCashProvidedByUsedInOperatingActivities"],
            "duration",
            "USD",
        ),
        (
            "capex",
            "Capital expenditure",
            ["PaymentsToAcquirePropertyPlantAndEquipment"],
            "duration",
            "USD",
        ),
        (
            "depreciation",
            "Depreciation and amortisation",
            [
                "DepreciationDepletionAndAmortization",
                "DepreciationAndAmortization",
                "Depreciation",
            ],
            "duration",
            "USD",
        ),
        (
            "stock_compensation",
            "Stock-based compensation",
            ["ShareBasedCompensation"],
            "duration",
            "USD",
        ),
        (
            "dividends_paid",
            "Dividends paid",
            ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
            "duration",
            "USD",
        ),
        (
            "buybacks",
            "Share repurchases",
            ["PaymentsForRepurchaseOfCommonStock"],
            "duration",
            "USD",
        ),
    ],
}

# Ratio definitions shown on the page. "avg" means the average of the year-start and
# year-end balance.
METRICS = [
    {
        "key": "gross_margin",
        "name": "Gross margin",
        "formula": "gross profit / revenue",
        "unit": "%",
    },
    {
        "key": "operating_margin",
        "name": "Operating margin",
        "formula": "operating income / revenue",
        "unit": "%",
    },
    {
        "key": "net_margin",
        "name": "Net margin",
        "formula": "net income / revenue",
        "unit": "%",
    },
    {
        "key": "fcf_margin",
        "name": "FCF margin",
        "formula": "(operating cash flow - capex) / revenue",
        "unit": "%",
    },
    {
        "key": "effective_tax_rate",
        "name": "Effective tax rate",
        "formula": "income tax / pretax income",
        "unit": "%",
    },
    {
        "key": "roe",
        "name": "Return on equity",
        "formula": "net income / avg shareholders' equity",
        "unit": "%",
    },
    {
        "key": "roa",
        "name": "Return on assets",
        "formula": "net income / avg total assets",
        "unit": "%",
    },
    {
        "key": "roic",
        "name": "Return on invested capital",
        "formula": "EBIT x (1 - effective tax rate) / "
        "(total debt + equity - cash - short-term investments)",
        "unit": "%",
    },
    {
        "key": "current_ratio",
        "name": "Current ratio",
        "formula": "current assets / current liabilities",
        "unit": "x",
    },
    {
        "key": "quick_ratio",
        "name": "Quick ratio",
        "formula": "(cash + short-term investments + receivables) / "
        "current liabilities",
        "unit": "x",
    },
    {
        "key": "debt_to_equity",
        "name": "Debt / equity",
        "formula": "(long-term + short-term debt) / equity",
        "unit": "x",
    },
    {
        "key": "interest_coverage",
        "name": "Interest coverage",
        "formula": "EBIT / interest expense",
        "unit": "x",
    },
    {
        "key": "fcf",
        "name": "Free cash flow",
        "formula": "operating cash flow - capex",
        "unit": "USD",
    },
    # Market multiples: latest fiscal year with today's price.
    {
        "key": "pe",
        "name": "P/E",
        "formula": "price / diluted EPS",
        "unit": "x",
        "market": True,
    },
    {
        "key": "pb",
        "name": "P/B",
        "formula": "market cap / shareholders' equity",
        "unit": "x",
        "market": True,
    },
    {
        "key": "ev",
        "name": "Enterprise value",
        "formula": "market cap + total debt - cash - short-term investments",
        "unit": "USD",
        "market": True,
    },
    {
        "key": "ev_ebitda",
        "name": "EV / EBITDA",
        "formula": "EV / (EBIT + depreciation and amortisation)",
        "unit": "x",
        "market": True,
    },
    {
        "key": "ev_revenue",
        "name": "EV / revenue",
        "formula": "EV / revenue",
        "unit": "x",
        "market": True,
    },
    {
        "key": "earnings_yield",
        "name": "Earnings yield",
        "formula": "diluted EPS / price",
        "unit": "%",
        "market": True,
    },
    {
        "key": "fcf_yield",
        "name": "FCF yield",
        "formula": "free cash flow / market cap",
        "unit": "%",
        "market": True,
    },
]


def _annual(fact: dict, unit: str, kind: str) -> dict[str, dict]:
    """{fiscal-year-end ISO date: {value, filed}} from 10-K full-year observations; the
    latest filing wins."""
    out: dict[str, dict] = {}
    for item in (fact.get("units") or {}).get(unit, []):
        if item.get("form") != "10-K" or "val" not in item or not item.get("end"):
            continue
        try:
            end = date.fromisoformat(item["end"])
            if kind == "duration":
                if not item.get("start"):
                    continue
                days = (end - date.fromisoformat(item["start"])).days
                if not 330 <= days <= 380:
                    continue
            elif item.get("start"):
                continue
        except (TypeError, ValueError):
            continue
        key = end.isoformat()
        filed = item.get("filed") or ""
        if key not in out or filed > out[key]["filed"]:
            out[key] = {"value": float(item["val"]), "filed": filed}
    return out


def statements(facts: dict, years: int = 5) -> dict:
    """Annual statements for the last `years` fiscal years (newest first), with the
    concept used per line."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    lines: dict[str, dict] = {}
    ends: set[str] = set()
    for section, items in STATEMENTS.items():
        for key, label, concepts, kind, unit in items:
            merged: dict[str, float] = {}
            used = []
            for (
                concept
            ) in concepts:  # earlier concepts win; later ones fill missing years
                vals = _annual(gaap.get(concept) or {}, unit, kind)
                if vals:
                    used.append(concept)
                for end, v in vals.items():
                    merged.setdefault(end, v["value"])
            lines[key] = {
                "section": section,
                "label": label,
                "unit": unit,
                "concepts": used,
                "values": merged,
            }
            if key in ("revenue", "total_assets", "net_income"):
                ends |= set(merged)
    fy = sorted(ends, reverse=True)[:years]
    out = {
        "fiscal_year_ends": fy,
        "currency": "USD",
        "income": [],
        "balance": [],
        "cashflow": [],
    }
    for key, line in lines.items():
        out[line["section"]].append(
            {
                "key": key,
                "label": line["label"],
                "unit": line["unit"],
                "concept": line["concepts"][0] if line["concepts"] else None,
                "values": {e: line["values"].get(e) for e in fy},
                "_all": line["values"],
            }
        )
    return out


def _div(a, b):
    return a / b if a is not None and b not in (None, 0) else None


def _line(st: dict, key: str) -> dict:
    for section in ("income", "balance", "cashflow"):
        for row in st[section]:
            if row["key"] == key:
                return row["_all"]
    return {}


def _avg_balance(series: dict, end: str, ends_all: list[str]) -> float | None:
    """Average of this year-end balance and the previous fiscal year-end's, else the
    year-end value."""
    cur = series.get(end)
    if cur is None:
        return None
    earlier = [e for e in sorted(series) if e < end]
    prev = series.get(earlier[-1]) if earlier else None
    return (cur + prev) / 2 if prev is not None else cur


def year_ratios(st: dict, end: str) -> dict:
    """Operating ratios for one fiscal year end."""
    g = {
        k: _line(st, k)
        for k in (
            "revenue",
            "gross_profit",
            "cost_of_revenue",
            "operating_income",
            "net_income",
            "pretax_income",
            "income_tax",
            "interest_expense",
            "operating_cash_flow",
            "capex",
            "equity",
            "total_assets",
            "current_assets",
            "current_liabilities",
            "cash",
            "short_term_investments",
            "receivables",
            "long_term_debt",
            "short_term_debt",
        )
    }
    v = {k: s.get(end) for k, s in g.items()}
    if (
        v["gross_profit"] is None
        and v["revenue"] is not None
        and v["cost_of_revenue"] is not None
    ):
        v["gross_profit"] = v["revenue"] - v["cost_of_revenue"]
    fcf = (
        v["operating_cash_flow"] - v["capex"]
        if v["operating_cash_flow"] is not None and v["capex"] is not None
        else None
    )
    tax_rate = (
        _div(v["income_tax"], v["pretax_income"])
        if (v["pretax_income"] or 0) > 0
        else None
    )
    debt = (
        None
        if v["long_term_debt"] is None and v["short_term_debt"] is None
        else (v["long_term_debt"] or 0) + (v["short_term_debt"] or 0)
    )
    invested = None
    if debt is not None and v["equity"] is not None:
        invested = (
            debt + v["equity"] - (v["cash"] or 0) - (v["short_term_investments"] or 0)
        )
    nopat = (
        v["operating_income"] * (1 - tax_rate)
        if v["operating_income"] is not None and tax_rate is not None
        else None
    )
    quick_num = (
        None
        if v["cash"] is None
        else v["cash"] + (v["short_term_investments"] or 0) + (v["receivables"] or 0)
    )
    all_ends = st["fiscal_year_ends"]
    return {
        "gross_margin": _div(v["gross_profit"], v["revenue"]),
        "operating_margin": _div(v["operating_income"], v["revenue"]),
        "net_margin": _div(v["net_income"], v["revenue"]),
        "fcf_margin": _div(fcf, v["revenue"]),
        "effective_tax_rate": tax_rate,
        "roe": _div(v["net_income"], _avg_balance(g["equity"], end, all_ends)),
        "roa": _div(v["net_income"], _avg_balance(g["total_assets"], end, all_ends)),
        "roic": _div(nopat, invested) if invested and invested > 0 else None,
        "current_ratio": _div(v["current_assets"], v["current_liabilities"]),
        "quick_ratio": _div(quick_num, v["current_liabilities"]),
        "debt_to_equity": _div(debt, v["equity"])
        if v["equity"] and v["equity"] > 0
        else None,
        "interest_coverage": _div(v["operating_income"], v["interest_expense"]),
        "fcf": fcf,
    }


def market_ratios(
    st: dict,
    end: str,
    price: float | None,
    shares: float | None,
    market_cap: float | None = None,
) -> dict:
    """Multiples on the latest fiscal year with today's price. Market cap = price x
    shares unless given."""
    keys = ("pe", "pb", "ev", "ev_ebitda", "ev_revenue", "earnings_yield", "fcf_yield")
    if not price or price <= 0:
        return {k: None for k in keys}
    mcap = market_cap or (price * shares if shares else None)
    eps = _line(st, "eps_diluted").get(end)
    eq = _line(st, "equity").get(end)
    lt, sd = _line(st, "long_term_debt").get(end), _line(st, "short_term_debt").get(end)
    debt = None if lt is None and sd is None else (lt or 0) + (sd or 0)
    cash = _line(st, "cash").get(end)
    sti = _line(st, "short_term_investments").get(end) or 0
    ebit, da = (
        _line(st, "operating_income").get(end),
        _line(st, "depreciation").get(end),
    )
    rev = _line(st, "revenue").get(end)
    ocf, capex = _line(st, "operating_cash_flow").get(end), _line(st, "capex").get(end)
    fcf = ocf - capex if ocf is not None and capex is not None else None
    ev = (
        mcap + debt - cash - sti
        if mcap is not None and debt is not None and cash is not None
        else None
    )
    ebitda = ebit + da if ebit is not None and da is not None else None
    return {
        "pe": _div(price, eps) if eps and eps > 0 else None,
        "pb": _div(mcap, eq) if eq and eq > 0 else None,
        "ev": ev,
        "ev_ebitda": _div(ev, ebitda) if ebitda and ebitda > 0 else None,
        "ev_revenue": _div(ev, rev),
        "earnings_yield": _div(eps, price),
        "fcf_yield": _div(fcf, mcap),
    }


def build(
    facts: dict,
    price: float | None,
    shares: float | None,
    market_cap: float | None,
    price_currency: str | None,
    years: int = 5,
) -> dict:
    """Statements, ratios by year and market multiples for the API (internal series
    dropped)."""
    st = statements(facts, years)
    by_year = {end: year_ratios(st, end) for end in st["fiscal_year_ends"]}
    latest = st["fiscal_year_ends"][0] if st["fiscal_year_ends"] else None
    notes = []
    market = {}
    if latest:
        if price_currency and price_currency != st["currency"]:
            notes.append(
                f"Price is in {price_currency} and the filings in "
                f"{st['currency']}; market multiples "
                "are not computed."
            )
        else:
            market = market_ratios(st, latest, price, shares, market_cap)
    for section in ("income", "balance", "cashflow"):
        for row in st[section]:
            row.pop("_all", None)
    return {
        "currency": st["currency"],
        "fiscal_year_ends": st["fiscal_year_ends"],
        "latest": latest,
        "statements": {k: st[k] for k in ("income", "balance", "cashflow")},
        "ratios": by_year,
        "market": market,
        "market_inputs": {
            "price": price,
            "shares": shares,
            "market_cap": market_cap,
            "price_currency": price_currency,
        },
        "metrics": METRICS,
        "notes": notes,
    }
