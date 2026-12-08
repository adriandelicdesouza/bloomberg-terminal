"""Statements and ratios from SEC facts against worked examples (#28)."""

import pytest
from fastapi.testclient import TestClient

from backend import fundamentals as fd
from backend import main

FY = [
    ("2024-01-01", "2024-12-31", "2025-02-20"),
    ("2025-01-01", "2025-12-31", "2026-02-20"),
]


def dur(values, unit="USD"):
    return {
        "units": {
            unit: [
                {"start": s, "end": e, "val": v, "form": "10-K", "filed": f}
                for (s, e, f), v in zip(FY, values, strict=False)
            ]
        }
    }


def inst(values):
    return {
        "units": {
            "USD": [
                {"end": e, "val": v, "form": "10-K", "filed": f}
                for (_, e, f), v in zip(FY, values, strict=False)
            ]
        }
    }


FACTS = {
    "facts": {
        "us-gaap": {
            "Revenues": dur([800.0, 1000.0]),
            "CostOfRevenue": dur([500.0, 600.0]),
            "OperatingIncomeLoss": dur([160.0, 200.0]),
            "InterestExpense": dur([10.0, 20.0]),
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxes": dur([150.0, 180.0]),
            "IncomeTaxExpenseBenefit": dur([30.0, 36.0]),
            "NetIncomeLoss": dur([120.0, 144.0]),
            "EarningsPerShareDiluted": dur([1.2, 1.44], "USD/shares"),
            "NetCashProvidedByUsedInOperatingActivities": dur([180.0, 230.0]),
            "PaymentsToAcquirePropertyPlantAndEquipment": dur([40.0, 50.0]),
            "DepreciationDepletionAndAmortization": dur([30.0, 40.0]),
            "CashAndCashEquivalentsAtCarryingValue": inst([90.0, 100.0]),
            "ShortTermInvestments": inst([40.0, 50.0]),
            "AccountsReceivableNetCurrent": inst([70.0, 80.0]),
            "AssetsCurrent": inst([250.0, 300.0]),
            "Assets": inst([1100.0, 1300.0]),
            "LiabilitiesCurrent": inst([140.0, 150.0]),
            "LongTermDebtNoncurrent": inst([350.0, 300.0]),
            "LongTermDebtCurrent": inst([50.0, 50.0]),
            "StockholdersEquity": inst([500.0, 700.0]),
        }
    }
}


def test_statements_pick_annual_values_newest_first():
    st = fd.statements(FACTS)
    assert st["fiscal_year_ends"] == ["2025-12-31", "2024-12-31"]
    rev = next(r for r in st["income"] if r["key"] == "revenue")
    assert (
        rev["values"] == {"2025-12-31": 1000.0, "2024-12-31": 800.0}
        and rev["concept"] == "Revenues"
    )


def test_quarterly_and_amended_rows_are_ignored():
    facts = {
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-10-01",
                                "end": "2025-12-31",
                                "val": 300.0,
                                "form": "10-K",
                                "filed": "2026-02-20",
                            },
                            {
                                "start": "2025-01-01",
                                "end": "2025-12-31",
                                "val": 999.0,
                                "form": "10-Q",
                                "filed": "2026-02-20",
                            },
                            {
                                "start": "2025-01-01",
                                "end": "2025-12-31",
                                "val": 1000.0,
                                "form": "10-K",
                                "filed": "2026-02-20",
                            },
                            {
                                "start": "2025-01-01",
                                "end": "2025-12-31",
                                "val": 1010.0,
                                "form": "10-K",
                                "filed": "2026-06-01",
                            },
                        ]
                    }
                }
            }
        }
    }
    st = fd.statements(facts)
    assert (
        next(r for r in st["income"] if r["key"] == "revenue")["values"]["2025-12-31"]
        == 1010.0
    )  # latest filing


def test_ratios_worked_example():
    r = fd.year_ratios(fd.statements(FACTS), "2025-12-31")
    assert r["gross_margin"] == pytest.approx(
        0.40
    )  # (1000 - 600) / 1000, gross profit derived
    assert r["operating_margin"] == pytest.approx(0.20)
    assert r["net_margin"] == pytest.approx(0.144)
    assert r["fcf"] == pytest.approx(180.0) and r["fcf_margin"] == pytest.approx(0.18)
    assert r["effective_tax_rate"] == pytest.approx(0.20)
    assert r["roe"] == pytest.approx(144 / 600)  # average equity (500 + 700) / 2
    assert r["roa"] == pytest.approx(144 / 1200)
    assert r["roic"] == pytest.approx(
        200 * 0.8 / (350 + 700 - 100 - 50)
    )  # debt 300 + 50
    assert r["current_ratio"] == pytest.approx(2.0)
    assert r["quick_ratio"] == pytest.approx((100 + 50 + 80) / 150)
    assert r["debt_to_equity"] == pytest.approx(350 / 700)
    assert r["interest_coverage"] == pytest.approx(10.0)


def test_first_year_averages_fall_back_to_year_end():
    r = fd.year_ratios(fd.statements(FACTS), "2024-12-31")
    assert r["roe"] == pytest.approx(120 / 500)


def test_market_multiples_worked_example():
    m = fd.market_ratios(fd.statements(FACTS), "2025-12-31", price=24.0, shares=100.0)
    assert m["pe"] == pytest.approx(24 / 1.44)
    assert m["pb"] == pytest.approx(2400 / 700)
    assert m["ev"] == pytest.approx(2400 + 350 - 100 - 50)
    assert m["ev_ebitda"] == pytest.approx(2600 / 240)
    assert m["ev_revenue"] == pytest.approx(2.6)
    assert m["earnings_yield"] == pytest.approx(0.06) and m[
        "fcf_yield"
    ] == pytest.approx(180 / 2400)


def test_missing_inputs_give_none_not_zero():
    st = fd.statements({"facts": {"us-gaap": {"Revenues": dur([800.0, 1000.0])}}})
    r = fd.year_ratios(st, "2025-12-31")
    assert r["roe"] is None and r["current_ratio"] is None and r["gross_margin"] is None
    assert fd.market_ratios(st, "2025-12-31", None, None)["pe"] is None


def test_every_metric_has_formula_and_unit():
    keys = set(fd.year_ratios(fd.statements(FACTS), "2025-12-31")) | set(
        fd.market_ratios(fd.statements(FACTS), "2025-12-31", 10.0, 1.0)
    )
    assert keys == {m["key"] for m in fd.METRICS}
    assert all(m["formula"] and m["unit"] for m in fd.METRICS)


def test_build_skips_multiples_when_price_currency_differs():
    out = fd.build(FACTS, 24.0, 100.0, None, "CAD")
    assert out["market"] == {} and "not computed" in out["notes"][0]


def test_endpoint(monkeypatch):
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(main, "cache_set", lambda *a: None)
    monkeypatch.setattr(main, "_CIK_MAP", {"ACME": "0000000001"})
    monkeypatch.setattr(main, "fetch_sec_company_facts", lambda cik: FACTS)
    monkeypatch.setattr(
        main,
        "fetch_stock_detail",
        lambda t: {"price": 24.0, "market_cap": 2400.0, "currency": "USD"},
    )
    c = TestClient(main.app)
    d = c.get("/api/fundamentals/ACME").json()
    assert d["latest"] == "2025-12-31" and d["market"]["pe"] == pytest.approx(24 / 1.44)
    assert d["ratios"]["2025-12-31"]["roe"] == pytest.approx(0.24)
    assert "_all" not in d["statements"]["income"][0]
    assert c.get("/api/fundamentals/RY.TO").status_code == 422
