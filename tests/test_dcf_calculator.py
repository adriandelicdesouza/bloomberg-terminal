"""Classic DCF calculator: WACC (#4), validation (#6), diagnostics (#7), agreement with
dcf_core (#17)."""

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend import valuation_defaults as vd

BASE = {
    "shares": 1000,
    "net_debt": 500,
    "current_price": 20,
    "last_revenue": 10000,
    "assumptions": {"wacc": 9.37, "terminal_growth": 2.5, "ebit_margin": 20},
}


def body(**assumptions):
    b = {**BASE, "assumptions": {**BASE["assumptions"], **assumptions}}
    return {k: v for k, v in b.items()}


@pytest.fixture
def client():
    return TestClient(main.app, raise_server_exceptions=False)


# ── #4 WACC ───────────────────────────────────────────────────────────────────
def test_zero_debt_wacc_equals_cost_of_equity():
    w = vd.wacc(0.04, 1.2, 0.0425, 0.015, 0.25, market_cap=1e9, debt=0)
    assert (
        w["wacc"]
        == pytest.approx(w["cost_of_equity"])
        == pytest.approx(0.04 + 1.2 * 0.0425)
    )
    assert w["equity_weight"] == 1


def test_debt_financed_wacc_is_weighted():
    w = vd.wacc(0.04, 1.0, 0.05, 0.02, 0.25, market_cap=600, debt=400)
    ke, kd = 0.09, 0.06 * 0.75
    assert w["wacc"] == pytest.approx(0.6 * ke + 0.4 * kd)
    assert w["wacc"] < w["cost_of_equity"]


def test_debt_weight_is_capped_and_flagged():
    w = vd.wacc(0.04, 1.0, 0.05, 0.02, 0.25, market_cap=100, debt=900)
    assert w["debt_weight"] == vd.MAX_DEBT_WEIGHT and w["flags"] == ["high_leverage"]


def test_calculator_reports_cost_of_equity_separately_from_wacc():
    r = main.dcf_compute(
        body(
            wacc=None,
            rf_rate=4.0,
            beta=1.2,
            erp=4.25,
            debt_spread=1.5,
            market_cap=1e6,
            total_debt=0,
            tax_rate=25,
        )
    )
    assert r["wacc_detail"]["source"] == "CAPM with debt weight"
    assert r["wacc_detail"]["cost_of_equity_pct"] == pytest.approx(
        4.0 + 1.2 * 4.25, abs=0.01
    )
    assert r["wacc_used_pct"] == pytest.approx(
        r["wacc_detail"]["cost_of_equity_pct"], abs=0.01
    )


def test_wacc_preview_endpoint_matches_calculator(client):
    a = {
        "rf_rate": 4.0,
        "beta": 1.1,
        "erp": 4.25,
        "debt_spread": 1.5,
        "tax_rate": 21,
        "market_cap": 800,
        "total_debt": 200,
    }
    w = client.post("/api/dcf/wacc", json=a).json()
    r = main.dcf_compute(body(wacc=None, **a))
    assert w["wacc"] == pytest.approx(r["wacc_used_pct"], abs=0.01)


# ── #6 validation ─────────────────────────────────────────────────────────────
def test_wacc_above_growth_calculates(client):
    assert client.post("/api/dcf/calculate", json=body()).status_code == 200


@pytest.mark.parametrize("wacc,tg", [(3.0, 3.0), (2.0, 3.0)])
def test_wacc_not_above_growth_is_refused(client, wacc, tg):
    r = client.post("/api/dcf/calculate", json=body(wacc=wacc, terminal_growth=tg))
    assert r.status_code == 400
    d = r.json()["detail"]
    assert d["field"] == "wacc" and "terminal growth" in d["message"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("terminal_growth", "abc"),
        ("terminal_growth", 9.0),
        ("terminal_growth", -5.0),
        ("tax_rate", 120),
        ("wacc", -1),
        ("wacc", 0),
        ("ebit_margin", 250),
        ("beta", True),
        ("periods", 0),
        ("periods", 11),
        ("periods", 2.5),
    ],
)
def test_invalid_assumptions_name_the_field(client, field, value):
    extra = (
        {"wacc": None} if field == "beta" else {}
    )  # beta is only read when WACC is built, not overridden
    r = client.post("/api/dcf/calculate", json=body(**{field: value, **extra}))
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["field"] == field


def test_non_finite_values_are_refused():
    for bad in (float("nan"), float("inf")):
        with pytest.raises(main.AssumptionError) as e:
            main.dcf_compute(body(terminal_growth=bad))
        assert e.value.field == "terminal_growth"


@pytest.mark.parametrize(
    "field,value",
    [("shares", 0), ("shares", -5), ("last_revenue", 0), ("net_debt", "x")],
)
def test_invalid_company_inputs(field, value):
    b = body()
    b[field] = value
    with pytest.raises(main.AssumptionError) as e:
        main.dcf_compute(b)
    assert e.value.field == field


def test_per_year_series_entries_are_checked():
    with pytest.raises(main.AssumptionError) as e:
        main.dcf_compute(body(growth_by_year=[5, 5, "x", 5, 5, 4, 4, 4, 4, 4]))
    assert e.value.field == "growth_by_year[3]"


def test_invalid_json_is_400(client):
    r = client.post(
        "/api/dcf/calculate",
        content=b"{not json",
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 400 and r.json()["detail"]["code"] == "invalid_json"


# ── #7 diagnostics ────────────────────────────────────────────────────────────
def test_reference_value_matches_a_first_principles_calculation():
    # Recomputed here step by step (#33): 5% growth years 1-5, 4% years 6-10, 20%
    # margin,
    # 25% tax, D&A and capex 3% of revenue, no working capital, end-of-period
    # discounting.
    w, g, rev, fcfs = 0.0937, 0.025, 10000.0, []
    for year in range(10):
        rev *= 1.05 if year < 5 else 1.04
        fcfs.append(rev * 0.20 * (1 - 0.25) + rev * 0.03 - rev * 0.03)
    ev = (
        sum(f / (1 + w) ** t for t, f in enumerate(fcfs, 1))
        + fcfs[-1] * (1 + g) / (w - g) / (1 + w) ** 10
    )
    expected = (ev - 500) / 1000
    r = main.dcf_compute(body())
    assert r["diagnostics"]["intrinsic_value_per_share"] == pytest.approx(
        expected, rel=1e-12
    )
    assert r["intrinsic_value"] == pytest.approx(25.61, abs=0.005)  # regression pin


def test_diagnostics_are_consistent_and_independent():
    r = main.dcf_compute(body())
    d = r["diagnostics"]
    assert d["enterprise_value"] == pytest.approx(
        d["pv_explicit_fcf"] + d["pv_terminal_value"]
    )
    assert d["terminal_value_pct_ev"] == pytest.approx(
        d["pv_terminal_value"] / d["enterprise_value"] * 100
    )
    assert d["equity_value"] == pytest.approx(d["enterprise_value"] - d["net_debt"])
    assert d["intrinsic_value_per_share"] == pytest.approx(
        d["equity_value"] / BASE["shares"]
    )
    assert d["wacc_minus_g_pct"] == pytest.approx(
        d["wacc_pct"] - d["terminal_growth_pct"]
    )
    assert d["wacc_pct"] == pytest.approx(9.37) and d[
        "terminal_growth_pct"
    ] == pytest.approx(2.5)
    assert r["intrinsic_value"] == pytest.approx(
        round(d["intrinsic_value_per_share"], 2)
    )
    assert (
        r["sensitivity"][2]["values"][2] == r["intrinsic_value"]
    )  # grid centre = headline


def test_normal_case_has_no_flags():
    r = main.dcf_compute(body(wacc=12, terminal_growth=2, ebit_margin=15))
    assert r["diagnostics"]["flags"] == [] and r["warnings"] == []


def test_extreme_case_raises_each_flag():
    r = main.dcf_compute(
        {
            **body(
                wacc=4.0,
                terminal_growth=2.0,
                growth_by_year=[80, 5, 5, 5, 5, 5, 5, 5, 5, -50],
                margin_by_year=[60, -30, 5, 5, 5, 5, 5, 5, 5, -40],
            ),
            "net_debt": 1e9,
        }
    )
    codes = {f["code"] for f in r["diagnostics"]["flags"]}
    assert {
        "thin_spread",
        "negative_fcf",
        "negative_terminal_fcf",
        "extreme_growth",
        "extreme_margin",
        "negative_equity",
    } <= codes


def test_high_terminal_share_flag():
    r = main.dcf_compute(body(wacc=4.5, terminal_growth=2.5))
    assert r["terminal_share_pct"] > 75
    assert "high_terminal_share" in {f["code"] for f in r["diagnostics"]["flags"]}


def test_diagnostics_do_not_change_the_value():
    a = main.dcf_compute(body(wacc=4.0, terminal_growth=2.0))  # flagged
    b = main.dcf_compute(body(wacc=4.0, terminal_growth=2.0))
    assert a["intrinsic_value"] == b["intrinsic_value"]
    # same value computed by hand from the projected FCFs
    w, g = 0.04, 0.02
    f = a["projected_fcfs"]
    ev = sum(x / (1 + w) ** i for i, x in enumerate(f, 1)) + f[-1] * (1 + g) / (
        w - g
    ) / (1 + w) ** len(f)
    assert a["intrinsic_value"] == pytest.approx((ev - 500) / 1000, rel=1e-3)


def test_zero_price_gives_no_upside():
    r = main.dcf_compute({**body(), "current_price": 0})
    assert r["upside"] is None and r["signal"] == "NO PRICE"


# ── #17 identical inputs through the engine's cross-check kernel ──────────────
def test_classic_calculator_agrees_with_dcf_core():
    from dcf_core.forecast import forecast_ufcf
    from dcf_core.valuation import calculate_dcf

    growth = [12, 10, 9, 8, 7, 6, 5, 4, 4, 3]
    margin = [18, 19, 20, 21, 22, 22, 22, 22, 22, 22]
    a = dict(
        growth_by_year=growth,
        margin_by_year=margin,
        tax_rate=21,
        da_pct=4,
        capex_pct=5,
        nwc_pct=0,
        wacc=8.5,
        terminal_growth=vd.TERMINAL_GROWTH,
    )
    r = main.dcf_compute(
        {
            "shares": 250,
            "net_debt": 1200,
            "current_price": 40,
            "last_revenue": 5000,
            "assumptions": a,
        }
    )
    n = len(growth)
    ufcf = forecast_ufcf(
        5000,
        [x / 100 for x in growth],
        [x / 100 for x in margin],
        [0.21] * n,
        [0.04] * n,
        [0.05] * n,
        [0.0] * n,
    )
    ref = calculate_dcf(ufcf, 0.085, vd.TERMINAL_GROWTH / 100, 1200, 0, 250)
    assert r["diagnostics"]["intrinsic_value_per_share"] == pytest.approx(
        ref["implied_share_price"], rel=1e-9
    )
    assert r["diagnostics"]["enterprise_value"] == pytest.approx(
        ref["enterprise_value"], rel=1e-9
    )
