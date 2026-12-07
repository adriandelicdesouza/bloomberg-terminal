"""Classic DCF on erp_engine (#62): adapter mapping, working-capital terminal value, route uses the engine."""

import pytest
from fastapi.testclient import TestClient

from backend import dcf_adapter, main

BODY = {
    "shares": 1000,
    "net_debt": 500,
    "current_price": 20,
    "last_revenue": 10000,
    "assumptions": {
        "wacc": 9.0,
        "terminal_growth": 2.0,
        "ebit_margin": 20,
        "tax_rate": 25,
        "da_pct": 3,
        "capex_pct": 4,
        "nwc_pct": 15,
        "periods": 5,
        "rev_growth_1_5": 12,
    },
}


def classic(**kw):
    base = dict(
        last_revenue=10000.0,
        growth=[0.12] * 5,
        margins=[0.20] * 5,
        tax=0.25,
        da_pct=0.03,
        capex_pct=0.04,
        nwc_pct=0.15,
        terminal_growth=0.02,
        wacc=0.09,
        net_debt=500.0,
        shares=1000.0,
    )
    return dcf_adapter.ClassicInputs(**{**base, **kw})


def test_adapter_maps_page_inputs_to_engine_inputs():
    inp = dcf_adapter.to_engine_inputs(classic())
    assert inp.convention.value == "end_of_period"
    assert inp.terminal.form is dcf_adapter.TERMINAL_FORM
    assert len(inp.operating.years) == 5
    assert (
        inp.operating.nwc_0 == inp.operating.revenue_0 * inp.operating.years[0].nwc_pct
    )
    assert inp.bridge.debt == 500 and inp.bridge.cash == 0
    neg = dcf_adapter.to_engine_inputs(classic(net_debt=-300.0))
    assert neg.bridge.debt == 0 and neg.bridge.cash == 300


def test_flows_match_the_classic_definition():
    r = dcf_adapter.value(classic())
    rev, prev = 10000 * 1.12, 10000
    fcf1 = rev * 0.20 * 0.75 + rev * 0.03 - rev * 0.04 - 0.15 * (rev - prev)
    assert r["fcfs"][0] == pytest.approx(fcf1)
    assert r["revenues"][-1] == pytest.approx(10000 * 1.12**5)


def test_working_capital_terminal_uses_terminal_growth():
    """Terminal FCF = pre-WC FCF_N * (1+g) - nwc% * Rev_N * g, not FCF_N * (1+g)."""
    r = dcf_adapter.value(classic())
    rev_n, rev_n1 = 10000 * 1.12**5, 10000 * 1.12**4
    pre_wc = r["fcfs"][-1] + 0.15 * (rev_n - rev_n1)
    expected = pre_wc * 1.02 - 0.15 * rev_n * 0.02
    assert r["terminal_fcf"] == pytest.approx(expected)
    assert (
        r["terminal_fcf"] > r["fcfs"][-1] * 1.02
    )  # the old formula understated it at 12% growth
    assert r["terminal_value"] == pytest.approx(expected / (0.09 - 0.02))


def test_no_working_capital_matches_the_simple_gordon():
    r = dcf_adapter.value(classic(nwc_pct=0.0))
    assert r["terminal_fcf"] == pytest.approx(r["fcfs"][-1] * 1.02)


def test_route_returns_engine_result_version_and_provenance():
    out = TestClient(main.app).post("/api/dcf/calculate", json=BODY).json()
    direct = dcf_adapter.value(classic())
    assert out["intrinsic_value"] == round(direct["per_share"], 2)
    assert (
        out["engine"]["name"] == "erp_engine"
        and out["engine"]["version"] == direct["engine_version"]
    )
    assert out["engine"]["input_hash"] == direct["input_hash"]
    assert out["input_provenance"]["nwc_pct"] == "request"
    assert out["input_provenance"]["beta"] == "default"
    assert out["diagnostics"]["terminal_fcf"] == pytest.approx(direct["terminal_fcf"])


def test_route_uses_the_engine(monkeypatch):
    """Patch the engine call: the headline, table and sensitivity all come from it."""
    calls = []
    real = dcf_adapter.run_valuation

    def spy(inp):
        calls.append(inp)
        return real(inp)

    monkeypatch.setattr(dcf_adapter, "run_valuation", spy)
    out = TestClient(main.app).post("/api/dcf/calculate", json=BODY).json()
    assert len(calls) == 1 + 25  # headline + 5x5 sensitivity grid
    assert out["sensitivity"][2]["values"][2] == out["intrinsic_value"]


def test_main_has_no_dcf_arithmetic():
    import inspect

    src = inspect.getsource(main.dcf_compute)
    for pattern in ("(1 + wacc) **", "/ (wacc - tgr)", "nwc_pct * (rev"):
        assert pattern not in src
