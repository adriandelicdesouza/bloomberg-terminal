"""Confluence scoring has one implementation (#12, #21); the engine audit fails on large gaps (#12)."""

import json
import math
import sys
import types

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend import engine_api, main
from backend import signals_api as sa
from backend import signals_engine as se

W = se.DEFAULT_WEIGHTS


def fams(**z):
    return {k: {"z": v} for k, v in z.items()}


# ── verdict logic ─────────────────────────────────────────────────────────────
def test_long_candidate_needs_score_and_agreement():
    c = se.confluence(
        fams(valuation=1.0, relative=0.8, momentum=0.7, analyst=0.1, reversion=0.0), W
    )
    assert c["verdict"] == "LONG CANDIDATE" and c["agree"] == 3


def test_lean_long_when_too_few_families_agree():
    c = se.confluence(fams(valuation=2.0, relative=0.2, momentum=0.1), W)
    assert c["score"] >= 0.5 and c["agree"] == 1 and c["verdict"] == "LEAN LONG"


def test_avoid_and_lean_short():
    assert (
        se.confluence(fams(valuation=-1, relative=-1, momentum=-1), W)["verdict"]
        == "AVOID / TRIM"
    )
    assert se.confluence(fams(valuation=-2, relative=0.1), W)["verdict"] == "LEAN SHORT"


def test_neutral_below_threshold():
    assert se.confluence(fams(valuation=0.2, relative=-0.1), W)["verdict"] == "NEUTRAL"


def test_no_data():
    c = se.confluence({}, W)
    assert c["verdict"] == "NO DATA" and c["score"] is None and c["conviction"] == 0.0


def test_mispricing_rule():
    c = se.confluence(fams(valuation=1.2, relative=1.1, momentum=-0.5), W)
    assert c["mispricing"] == "UNDERVALUED"
    c = se.confluence(
        fams(valuation=1.2, relative=1.1, momentum=-1.5), W
    )  # momentum strongly disagrees
    assert c["mispricing"] is None


def test_weighted_score_value():
    c = se.confluence(
        fams(valuation=1.0, relative=-1.0), {"valuation": 0.3, "relative": 0.1}
    )
    assert c["score"] == pytest.approx((0.3 - 0.1) / 0.4)


# ── one implementation: score_row ─────────────────────────────────────────────
ROW = {
    "ticker": "X",
    "weight": 0.5,
    "families": {"valuation": 9.9, "relative": 0.6, "momentum": 0.7},
    "dcf": {"mean": 150.0, "sd": 10.0, "price": 100.0, "conf": 0.5, "excluded": []},
}


def test_valuation_is_clipped_then_scaled_by_confidence():
    # (150 - 100) / (10 x 2.5) = 2.0 -> clip 2.0 -> x 0.5 = 1.0; the stored family value is ignored.
    r = se.score_row(ROW)
    assert r["fam"]["valuation"] == pytest.approx(1.0)
    big = {
        **ROW,
        "dcf": {**ROW["dcf"], "mean": 400.0},
    }  # z 12 -> clip 3 -> x 0.5 = 1.5 (not clip(6) = 3)
    assert se.score_row(big)["fam"]["valuation"] == pytest.approx(1.5)


def test_widen_and_center():
    assert se.score_row(ROW, widen=1.0)["fam"]["valuation"] == pytest.approx(
        1.5
    )  # 5 -> clip 3 -> x0.5
    centred = se.score_row(ROW, center=True, dcf_bias=math.log(1.5))  # ref = 150 -> z 0
    assert centred["fam"]["valuation"] == pytest.approx(0.0)


def test_excluded_dcf_has_no_valuation_family():
    r = se.score_row({**ROW, "dcf": {**ROW["dcf"], "excluded": ["financial_company"]}})
    assert "valuation" not in r["fam"]


def test_summary_portfolio_confluence_is_weight_times_score():
    rows = [se.score_row(ROW), se.score_row({**ROW, "ticker": "Y", "weight": None})]
    s = se.summarize_rows(rows)
    assert (
        s["portfolio_confluence"] == pytest.approx(0.5 * rows[0]["score"])
        and s["held_scored"] == 1
    )


def test_rescore_endpoint_uses_the_same_function(tmp_path, monkeypatch):
    latest = tmp_path / "latest.json"
    latest.write_text(
        json.dumps({"rows": [ROW], "dcf_bias": None, "asof": "now", "diag": {}})
    )
    monkeypatch.setattr(sa, "LATEST", latest)
    client = TestClient(main.app, raise_server_exceptions=False)
    body = {
        "weights": {**W, "analyst": 0.0},
        "widen": 1.5,
        "thr": 0.4,
        "min_agree": 2,
        "center": False,
    }
    got = client.post("/api/signals/rescore", json=body).json()
    want = se.score_row(ROW, body["weights"], 1.5, 0.4, 2, False, None)
    assert (
        got["rows"][0]["score"] == pytest.approx(want["score"])
        and got["rows"][0]["verdict"] == want["verdict"]
    )
    assert got["summary"]["portfolio_confluence"] == pytest.approx(0.5 * want["score"])
    assert (
        client.post("/api/signals/rescore", json={"weights": {"bogus": 1}}).status_code
        == 400
    )
    assert client.post("/api/signals/rescore", json={"widen": 9}).status_code == 422


def test_latest_replaces_the_retired_backtest_note(tmp_path, monkeypatch):
    latest = tmp_path / "latest.json"
    latest.write_text(
        json.dumps(
            {"rows": [ROW], "note": "80% band held ~42%", "asof": "x", "diag": {}}
        )
    )
    monkeypatch.setattr(sa, "LATEST", latest)
    d = TestClient(main.app).get("/api/signals/latest").json()
    assert (
        "42%" not in d["note"]
        and "unvalidated" in d["note"]
        and d["rows"][0]["verdict"]
    )


def test_frontend_no_longer_rescores_in_javascript():
    src = open(main.BASE_DIR / "frontend" / "static" / "signals.js").read()
    assert "function score(" not in src and "S.thr) v =" not in src


# ── engine audit thresholds ───────────────────────────────────────────────────
def test_audit_ok_within_thresholds():
    a = engine_api.audit_checks(
        {
            "polytope_model": {"price": 100},
            "erp_engine": {"price": 101.5},
            "dcf_core": {"price": 93},
        }
    )
    assert a["status"] == "ok" and [c["status"] for c in a["checks"]] == ["ok", "ok"]


def test_audit_fails_above_threshold():
    a = engine_api.audit_checks(
        {
            "polytope_model": {"price": 100},
            "erp_engine": {"price": 103},
            "dcf_core": {"price": 80},
        }
    )
    assert a["status"] == "fail"
    assert {c["engine"]: c["status"] for c in a["checks"]} == {
        "erp_engine": "fail",
        "dcf_core": "fail",
    }
    assert a["checks"][0]["gap_pct"] == pytest.approx(3.0)


def test_audit_engine_error_is_incomplete():
    a = engine_api.audit_checks(
        {
            "polytope_model": {"price": 100},
            "erp_engine": {"error": "ValueError: x"},
            "dcf_core": {"price": 99},
        }
    )
    assert a["status"] == "incomplete" and a["checks"][0]["reason"] == "ValueError: x"


# ── documented difference: net debt (#17) ─────────────────────────────────────
def test_classic_net_debt_subtracts_long_term_securities_engine_does_not(monkeypatch):
    from nd_geometry import filings

    from tests.test_dcf_historical_periods import FakeTicker, mock_dcf_data

    class T(FakeTicker):
        def __init__(self, ticker):
            super().__init__(ticker)
            self.info.update(totalDebt=1000, totalCash=100)
            self.balance_sheet = pd.DataFrame(
                {
                    "2025": {
                        "Cash Cash Equivalents And Short Term Investments": 300.0,
                        "Investments And Advances": 200.0,
                    }
                }
            )

    mod = types.ModuleType("yfinance")
    mod.Ticker = T
    monkeypatch.setitem(sys.modules, "yfinance", mod)
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(main, "cache_set", lambda *a: None)
    monkeypatch.setattr(main, "fetch_sec_historicals", lambda t: mock_dcf_data())
    monkeypatch.setattr(main, "fetch_fred_series", lambda s, limit=1: [{"value": 4.5}])
    r = main.fetch_dcf_historicals("TEST")
    assert r["net_debt"] == pytest.approx(1000 - 300 - 200)
    assert "long-term" in r["defaults"]["net_debt_note"]
    # The engine's cash concepts are current assets only.
    assert not [c for c in filings.SHORT_INVESTMENTS if "Noncurrent" in c]
