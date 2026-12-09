"""VAL inputs: the statement-to-engine mapping, WACC, belief draws and signals.

Pure tests: no database. Years are built by hand so every expected value is checkable.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from app.api.valuation import runner
from app.api.valuation.assumptions import Market, Unavailable, capm_wacc, derive
from app.api.valuation.history import Item, Year, total_debt

TODAY = dt.date(2026, 12, 8)


def _year(end: dt.date, revenue: int, ebit: int, **extra: int | None) -> Year:
    year = Year(end)
    values = {"revenue": revenue, "ebit": ebit, "cash": 50, "capex": revenue // 25}
    values.update({k: v for k, v in extra.items() if v is not None})
    for key, value in values.items():
        year.items[key] = Item(D(value), f"us-gaap:{key}", "0000000000-00-000001")
    return year


def _years() -> list[Year]:
    base = [1000, 920, 850, 800]
    return [
        _year(
            dt.date(2026 - i, 9, 30),
            rev,
            rev // 4,
            pretax=rev // 4,
            tax=rev // 20,
            da=rev // 33,
            current_assets=300,
            current_liabilities=250,
        )
        for i, rev in enumerate(base)
    ]


MARKET = Market(
    rf=D("0.042"),
    rf_date=dt.date(2026, 12, 4),
    erp=D("0.0423"),
    erp_date=dt.date(2025, 12, 31),
    beta_raw=D("1.1"),
    price=D("50"),
    price_date=dt.date(2026, 12, 7),
)
SHARES = (D(100), dt.date(2026, 10, 20), "0000000000-00-000002")


def test_derive_maps_history_to_drivers() -> None:
    a = derive(_years(), SHARES, MARKET, TODAY)
    assert a.revenue_0 == D(1000)
    assert a.ebit_margin == pytest.approx(D("0.25"), abs=D("0.001"))
    assert a.tax == pytest.approx(D("0.2"), abs=D("0.005"))  # 1/5 each year
    assert D("0.05") < a.growth0 < D("0.08")  # 3-year CAGR of 1000 / 800
    assert a.terminal_g == D("0.025")  # min(2.5%, rf - 0.5%)
    assert a.da_pct == pytest.approx(D("0.03"), abs=D("0.002"))  # about 1/33
    assert a.wacc > a.rf and a.ke > a.rf
    assert {n.key for n in a.notes} >= {"growth", "tax", "wacc", "rf", "erp", "beta"}


def test_missing_inputs_are_named_not_guessed() -> None:
    with pytest.raises(Unavailable, match="risk-free"):
        derive(
            _years(),
            SHARES,
            Market(None, None, D("0.04"), TODAY, D(1), D(50), TODAY),
            TODAY,
        )
    with pytest.raises(Unavailable, match="equity risk premium"):
        derive(
            _years(),
            SHARES,
            Market(D("0.04"), TODAY, None, None, D(1), D(50), TODAY),
            TODAY,
        )
    with pytest.raises(Unavailable, match="shares"):
        derive(_years(), None, MARKET, TODAY)
    with pytest.raises(Unavailable, match="annual periods"):
        derive(_years()[:2], SHARES, MARKET, TODAY)


def test_no_beta_is_flagged() -> None:
    market = Market(**{**MARKET.__dict__, "beta_raw": None})
    a = derive(_years(), SHARES, market, TODAY)
    assert a.beta == D(1)
    assert "beta_assumed" in a.flags


def test_debt_weight_is_capped_and_flagged() -> None:
    _ke, wacc, flags = capm_wacc(
        D("0.04"), D("1"), D("0.05"), D("0.015"), D("0.2"), D(100), D(900)
    )
    assert "debt_weight_capped" in flags
    # Half debt at (4% + 1.5%) x 0.8 = 4.4%, half equity at 9%.
    assert wacc == D("0.067")


def test_engine_run_is_deterministic_and_rolls_forward() -> None:
    a = derive(_years(), SHARES, MARKET, TODAY)
    first = runner.run(a, TODAY)
    second = runner.run(a, TODAY)
    assert first.per_share.value == second.per_share.value > 0
    assert first.input_hash == second.input_hash
    # Valuation date after the balance-sheet date is rolled forward by the engine.
    assert (
        any(c.code == "stale_balance_sheet" for c in first.validation.checks) is False
    )


def test_belief_is_seeded_and_ordered() -> None:
    a = derive(_years(), SHARES, MARKET, TODAY)
    b1 = runner.belief(a, TODAY, seed=7)
    b2 = runner.belief(a, TODAY, seed=7)
    assert b1 is not None and b2 is not None
    assert b1.p50 == b2.p50 and b1.p10 == b2.p10
    assert b1.p10 < b1.p50 < b1.p90
    assert len(b1.density) == runner.HIST_BINS


def test_signals() -> None:
    gap, status = runner.dcf_signal(D("60"), D("50"))
    assert gap == D("0.2") and status == "LONG"
    assert runner.dcf_signal(D("40"), D("50"))[1] == "SHORT"
    assert runner.dcf_signal(D("52"), D("50"))[1] == "FLAT"
    assert runner.trend_signal([D(1)] * 10) is None
    assert runner.verdict(["LONG", "LONG", "FLAT"]) == "LONG"
    assert runner.verdict(["LONG", "SHORT", "FLAT"]) == "FLAT"


def test_total_debt_sums_borrowings_only() -> None:
    year = Year(dt.date(2026, 9, 30))
    year.items["debt_noncurrent"] = Item(D(80), "us-gaap:x", "a")
    year.items["debt_current"] = Item(D(10), "us-gaap:y", "a")
    year.items["commercial_paper"] = Item(D(5), "us-gaap:z", "a")
    assert total_debt(year)[0] == D(95)
    assert total_debt(Year(dt.date(2026, 9, 30)))[0] is None


def test_derived_ebit_is_flagged_and_explained() -> None:
    years = _years()
    for y in years:
        y.items["ebit"] = Item(
            y.items["ebit"].value, "derived:pretax+interest_expense", "a"
        )
    a = derive(years, SHARES, MARKET, TODAY)
    assert "ebit_derived" in a.flags
    margin_note = next(n for n in a.notes if n.key == "ebit_margin")
    assert "pretax income plus interest" in margin_note.rule


def test_capex_accepts_productive_assets_tag() -> None:
    # Amazon reports capex as PaymentsToAcquireProductiveAssets, not the PP&E tag.
    # Without this alias its VAL inputs were unavailable ("no capital expenditure").
    from app.api.valuation.history import FLOW_TAGS

    assert "PaymentsToAcquireProductiveAssets" in FLOW_TAGS["capex"]
    assert "PaymentsToAcquirePropertyPlantAndEquipment" in FLOW_TAGS["capex"]


def test_cash_accepts_bank_cash_due_from_banks() -> None:
    # Banks such as Citi report CashAndDueFromBanks rather than cash equivalents.
    from app.api.valuation.history import INSTANT_TAGS

    assert "CashAndDueFromBanks" in INSTANT_TAGS["cash"]


def test_capex_accepts_reit_capital_improvements() -> None:
    # REITs (ESS, MAA, O) report capex as capital improvements, not PP&E purchases.
    from app.api.valuation.history import FLOW_TAGS

    assert "PaymentsForCapitalImprovements" in FLOW_TAGS["capex"]
