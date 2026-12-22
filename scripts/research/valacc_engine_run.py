# ruff: noqa: E501
"""Valuation accuracy run: SEC companyfacts -> engine inputs -> grid -> error scoring.

Research only. Run with PYTHONPATH=packages/engine/src. Stdlib + erp_engine only; nothing
imports app. The mapping copies the tag tables and rules from app/api/valuation
(history.py, assumptions.py). SEC_USER_AGENT comes from the environment, never from code.
Raw companyfacts are cached under data/valuation-accuracy/raw/companyfacts (git-ignored).
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import os
import statistics
import sys
import time
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Any

from erp_engine.api import run_valuation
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

D = Decimal
ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "docs" / "research" / "valuation-accuracy"
RAW = ROOT / "data" / "valuation-accuracy" / "raw"
FLOW = {
    "revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "RevenuesNetOfInterestExpense",
        "InterestAndDividendIncomeOperating",
        "RealEstateRevenueNet",
        "OperatingRevenue",
    ],
    "ebit": ["OperatingIncomeLoss", "OperatingIncomeLossFromContinuingOperations"],
    "pretax": [
        "IncomeLossBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ],
    "interest_expense": ["InterestExpense", "InterestExpenseNonoperating"],
    "tax": ["IncomeTaxExpenseBenefit"],
    "da": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "DepreciationAndAmortization",
        "Depreciation",
    ],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
        "PropertyPlantAndEquipmentAdditions",
        "PaymentsForCapitalImprovements",
        "PaymentsToAcquireAndDevelopRealEstate",
        "PaymentsToDevelopRealEstateAssets",
    ],
}
INST = {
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
    "equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
}
CLIP_G = (D("-0.05"), D("0.15"))
TERM_G_CAP = D("0.025")
STAT_TAX = D("0.21")
FC = 5
# Annual report forms. 10-K for domestic filers; 20-F for foreign private issuers (widened in run 2).
ANNUAL_FORMS = ("10-K", "10-K/A", "20-F", "20-F/A")


def fetch_facts(cik: str, agent: str) -> dict[str, Any]:
    path = RAW / "companyfacts" / f"CIK{cik}.json"
    if path.exists():
        return json.loads(path.read_text())
    time.sleep(0.12)
    req = urllib.request.Request(
        f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
        headers={"User-Agent": agent},
    )
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - fixed host
        body = r.read()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return json.loads(body)


def _d(x: Any) -> D:
    return D(str(x))


def annual_flows(facts: dict, tags: list[str]) -> dict[dt.date, tuple[D, str]]:
    """Annual value per period end. Tags are merged per period: the first listed tag with a value for a period wins (run 2 widening; app history.py picks one tag only)."""
    out: dict[dt.date, tuple[D, str]] = {}
    us = facts.get("facts", {}).get("us-gaap", {})
    for tag in tags:
        for unit, rows in us.get(tag, {}).get("units", {}).items():
            if unit != "USD":
                continue
            for r in rows:
                if r.get("form") not in ANNUAL_FORMS or r.get("fp") != "FY":
                    continue
                if "start" not in r:
                    continue
                s, e = (
                    dt.date.fromisoformat(r["start"]),
                    dt.date.fromisoformat(r["end"]),
                )
                if not 350 <= (e - s).days <= 380:
                    continue
                end = e
                if end not in out:
                    out[end] = (_d(r["val"]), tag)
    return out


def instants(facts: dict, tags: list[str]) -> dict[dt.date, D]:
    out: dict[dt.date, D] = {}
    us = facts.get("facts", {}).get("us-gaap", {})
    for tag in tags:
        for unit, rows in us.get(tag, {}).get("units", {}).items():
            if unit != "USD":
                continue
            for r in rows:
                if r.get("form") not in ANNUAL_FORMS or r.get("fp") != "FY":
                    continue
                e = dt.date.fromisoformat(r["end"])
                out.setdefault(e, _d(r["val"]))
        if out:
            break
    return out


def map_ticker(facts: dict) -> dict[str, Any] | None:
    """Engine drivers for one ticker, or None with a reason string in 'unavailable'."""
    flows = {k: annual_flows(facts, v) for k, v in FLOW.items()}
    rev = flows["revenue"]
    ends = sorted(rev, reverse=True)[:4]
    if len(ends) < 2:
        return {"unavailable": "fewer than 2 annual revenue periods in 10-K facts"}
    latest = ends[0]
    revenue_0 = rev[latest][0]
    if revenue_0 <= 0:
        return {"unavailable": "latest revenue not positive"}
    n = min(3, len(ends) - 1)
    oldest = rev[ends[n]][0]
    if oldest <= 0:
        return {"unavailable": "no usable revenue base"}
    cagr = (revenue_0 / oldest) ** (D(1) / D(n)) - 1
    growth0 = min(max(cagr, CLIP_G[0]), CLIP_G[1])
    ebit = flows["ebit"]
    margins = [ebit[e][0] / rev[e][0] for e in ends[:3] if e in ebit and rev[e][0] > 0]
    if not margins:
        return {"unavailable": "no operating income in 10-K facts"}
    margin = sum(margins, D(0)) / len(margins)
    tax_rates = []
    for e in ends:
        pt = flows["pretax"].get(e, (None,))[0]
        tx = flows["tax"].get(e, (None,))[0]
        if pt and tx is not None and pt > 0 and 0 <= tx / pt <= D("0.5"):
            tax_rates.append(tx / pt)
    tax = (
        min(max(D(str(statistics.median(tax_rates))), D("0.10")), D("0.40"))
        if tax_rates
        else STAT_TAX
    )
    capex_r = [
        abs(flows["capex"][e][0]) / rev[e][0]
        for e in ends
        if e in flows["capex"] and rev[e][0] > 0
    ]
    if not capex_r:
        return {"unavailable": "no capex in 10-K facts"}
    capex_pct = D(str(statistics.median(capex_r)))
    da_r = [
        flows["da"][e][0] / rev[e][0]
        for e in ends
        if e in flows["da"] and rev[e][0] > 0
    ]
    da_pct = D(str(statistics.median(da_r))) if da_r else capex_pct
    ins = {k: instants(facts, v) for k, v in INST.items()}
    cash_end = next((e for e in sorted(ins["cash"], reverse=True)), None)
    if cash_end is None:
        return {"unavailable": "no cash balance in 10-K facts"}
    cash = ins["cash"][cash_end]
    nwc_r = []
    for e in ends:
        ca, cl, ch = (
            ins["current_assets"].get(e),
            ins["current_liabilities"].get(e),
            ins["cash"].get(e),
        )
        if ca is None or cl is None or ch is None:
            continue
        sti = ins["sti"].get(e, D(0))
        sdebt = ins["debt_current"].get(e, D(0)) + ins["commercial_paper"].get(e, D(0))
        if rev[e][0] > 0:
            nwc_r.append(((ca - ch - sti) - (cl - sdebt)) / rev[e][0])
    nwc_pct = D(str(statistics.median(nwc_r))) if nwc_r else D(0)
    debt = None
    nc = ins["debt_noncurrent"].get(cash_end)
    if nc is not None:
        debt = (
            nc
            + ins["debt_current"].get(cash_end, D(0))
            + ins["commercial_paper"].get(cash_end, D(0))
        )
    else:
        lt = ins["debt_total_lt"].get(cash_end)
        debt = (
            (lt + ins["commercial_paper"].get(cash_end, D(0)))
            if lt is not None
            else D(0)
        )
    shares = None
    dei = (
        facts.get("facts", {})
        .get("dei", {})
        .get("EntityCommonStockSharesOutstanding", {})
        .get("units", {})
        .get("shares", [])
    )
    if dei:
        last = max(dei, key=lambda r: r["end"])
        shares = (_d(last["val"]), dt.date.fromisoformat(last["end"]))
    if shares is None:
        return {"unavailable": "no dei shares outstanding fact"}
    return {
        "revenue_0": revenue_0,
        "growth0": growth0,
        "margin": margin,
        "tax": tax,
        "capex_pct": capex_pct,
        "da_pct": da_pct,
        "nwc_pct": nwc_pct,
        "cash": cash,
        "debt": debt,
        "ppe_net": ins["ppe_net"].get(cash_end),
        "equity": ins["equity"].get(cash_end),
        "shares": shares[0],
        "shares_date": shares[1],
        "bs_date": cash_end,
    }


def build_inputs(
    m: dict,
    wacc: D,
    g: D,
    margin_mult: D,
    capex_mult: D,
    tax_override: D | None,
    today: dt.date,
    da_mult: D = Decimal(1),
) -> ValuationInputs:
    tax = tax_override if tax_override is not None else m["tax"]
    gt = g
    span = D(FC - 1)
    growth = tuple(m["growth0"] + (gt - m["growth0"]) * D(i) / span for i in range(FC))
    years = tuple(
        YearDrivers(
            growth[i],
            m["margin"] * margin_mult,
            tax,
            m["da_pct"] * da_mult,
            m["capex_pct"] * capex_mult,
            m["nwc_pct"],
            D(0),
        )
        for i in range(FC)
    )
    kd = D(
        "0.05"
    )  # fixed cost of debt: no rate source in scope; documented as a limitation
    return ValuationInputs(
        method=Method.FCFF,
        currency="USD",
        balance_sheet_date=m["bs_date"],
        valuation_date=max(today, m["bs_date"]),
        convention=Convention.END_OF_PERIOD,
        operating=Operating(
            revenue_0=m["revenue_0"],
            nwc_0=m["revenue_0"] * m["nwc_pct"],
            years=years,
            debt_0=m["debt"],
            cost_of_debt=kd,
            cash_0=m["cash"],
            ppe_net_0=m["ppe_net"],
            equity_0=m["equity"],
        ),
        terminal=Terminal(TerminalForm.SIMPLE_STEADY_NWC, gt),
        shares=Shares(m["shares"], m["shares_date"]),
        discount_rates=(wacc,),
        cost_of_equity=wacc,
        bridge=Bridge(cash=m["cash"], debt=m["debt"]),
    )


def grid() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for wacc, g, mm, cm, tx, dm in itertools.product(
        ["0.08", "0.09", "0.10"],
        ["0.02", "0.025"],
        ["0.9", "1.0", "1.1"],
        ["1.0", "1.25"],
        [None, "0.21"],
        ["0.9", "1.0", "1.1"],
    ):
        name = f"w{wacc}_g{g}_m{mm}_c{cm}_d{dm}_t{'map' if tx is None else tx}"
        out[name] = {
            "wacc": D(wacc),
            "g": D(g),
            "margin_mult": D(mm),
            "capex_mult": D(cm),
            "da_mult": D(dm),
            "tax": None if tx is None else D(tx),
        }
    return out


BASELINE = "w0.09_g0.025_m1.0_c1.0_d1.0_tmap"


def main() -> int:
    agent = os.environ.get("SEC_USER_AGENT", "").strip()
    batch = json.loads((RES / "batch.json").read_text())
    st = json.loads((RES / "street_yfinance.json").read_text())
    street = {r["ticker"]: r["street"]["price_target_mean"] for r in st["rows"]}
    (RAW / "companyfacts").mkdir(parents=True, exist_ok=True)
    today = dt.date(2026, 12, 22)
    mapped: dict[str, dict] = {}
    unavailable: dict[str, str] = {}
    for m in batch["members"]:
        t = m["ticker"]
        try:
            facts = fetch_facts(m["cik"], agent)
        except Exception as exc:  # noqa: BLE001 - recorded
            unavailable[t] = f"companyfacts fetch failed: {type(exc).__name__}"
            continue
        r = map_ticker(facts)
        if "unavailable" in r:
            unavailable[t] = r["unavailable"]
        else:
            mapped[t] = r
    usable = [t for t in mapped if street.get(t, {}).get("status") == "available"]
    no_street = [t for t in mapped if t not in usable]
    print(
        f"mapped {len(mapped)}, unavailable {len(unavailable)}, with street target {len(usable)}"
    )
    grid_sets = grid()
    scores_tune: dict[str, Decimal | None] = {}
    holdout_err: dict[str, Decimal | None] = {}
    tune = [
        t
        for t in usable
        if next(m for m in batch["members"] if m["ticker"] == t)["split"] == "tuning"
    ]
    hold = [t for t in usable if t not in tune]
    errs: dict[str, dict[str, D]] = {}
    fails: dict[str, int] = {}
    for name, p in grid_sets.items():
        errs[name] = {}
        for t in usable:
            try:
                inp = build_inputs(
                    mapped[t],
                    p["wacc"],
                    p["g"],
                    p["margin_mult"],
                    p["capex_mult"],
                    p["tax"],
                    today,
                    p["da_mult"],
                )
                res = run_valuation(inp, trace=False)
                ps = res.per_share.value
                s = D(str(street[t]["value"]))
                errs[name][t] = abs(D(str(ps)) - s) / s
            except Exception:  # noqa: BLE001 - counted, not guessed
                fails[name] = fails.get(name, 0) + 1

    def med(name: str, tickers: list[str]) -> D | None:
        vals = [errs[name][t] for t in tickers if t in errs[name]]
        return D(str(statistics.median(vals))) if vals else None

    for name in grid_sets:
        scores_tune[name] = med(name, tune)
        holdout_err[name] = med(name, hold)
    usable_scores = {k: v for k, v in scores_tune.items() if v is not None}
    best = min(usable_scores, key=lambda k: (usable_scores[k], k))
    import random

    rng = random.Random(20261222)

    def ci_diff(best_name: str) -> list[float] | None:
        common = [t for t in hold if t in errs[best_name] and t in errs[BASELINE]]
        if len(common) < 2:
            return None
        diffs = []
        for _ in range(2000):
            samp = [rng.choice(common) for _ in common]
            bm = statistics.median([float(errs[best_name][t]) for t in samp])
            base = statistics.median([float(errs[BASELINE][t]) for t in samp])
            diffs.append(bm - base)
        diffs.sort()
        return [diffs[int(0.025 * len(diffs))], diffs[int(0.975 * len(diffs)) - 1]]

    out = {
        "sec_user_agent_used": bool(agent),
        "holdout_diff_best_minus_baseline_95ci": ci_diff(best),
        "holdout_pairs_best": sum(1 for t in hold if t in errs[best]),
        "holdout_pairs_baseline": sum(1 for t in hold if t in errs[BASELINE]),
        "batch_members": len(batch["members"]),
        "mapped": len(mapped),
        "unavailable": unavailable,
        "with_street_target": len(usable),
        "tuning_with_target": len(tune),
        "holdout_with_target": len(hold),
        "street_missing_but_mapped": len(no_street),
        "engine_failures_by_set": fails,
        "baseline": BASELINE,
        "best": best,
        "best_tuning_mape": str(scores_tune[best]),
        "best_holdout_mape": str(holdout_err[best]),
        "baseline_tuning_mape": str(scores_tune[BASELINE]),
        "baseline_holdout_mape": str(holdout_err[BASELINE]),
        "scores": {
            k: {"tuning": str(scores_tune[k]), "holdout": str(holdout_err[k])}
            for k in grid_sets
        },
    }
    (RES / "results.json").write_text(json.dumps(out, indent=2) + "\n")
    print(
        json.dumps(
            {k: out[k] for k in out if k not in ("scores", "unavailable")}, indent=2
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
