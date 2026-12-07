"""Engine audit rows and thresholds (04-engines-and-analytics.md, "Engine audit, reframed")."""

import pytest

from backend import engine_api


def _eng(price):
    return {"price": price}


def _rows(a):
    return {r["row"]: r for r in a["rows"]}


def test_all_rows_pass_inside_thresholds():
    a = engine_api.audit_checks(
        {
            "erp_engine": _eng(100.0),
            "dcf_core": _eng(101.5),
            "belief": {"p10": 80.0, "p50": 98.0, "p90": 120.0},
            "prior_run": {"price": 95.0, "new_filing": False},
        }
    )
    assert a["status"] == "ok"
    assert _rows(a)["engine"]["status"] == "baseline"
    assert _rows(a)["oracle"]["status"] == "pass"
    assert _rows(a)["belief_median"]["status"] == "pass"
    assert _rows(a)["prior_run"]["status"] == "pass"


def test_oracle_gap_above_two_percent_is_flagged():
    a = engine_api.audit_checks({"erp_engine": _eng(100.0), "dcf_core": _eng(103.0)})
    oracle = _rows(a)["oracle"]
    assert oracle["status"] == "flag"
    assert oracle["gap_pct"] == pytest.approx(3.0)
    assert a["status"] == "fail"


def test_engine_outside_belief_band_is_flagged():
    a = engine_api.audit_checks(
        {
            "erp_engine": _eng(150.0),
            "belief": {"p10": 80.0, "p50": 98.0, "p90": 120.0},
        }
    )
    row = _rows(a)["belief_median"]
    assert row["status"] == "flag" and "outside" in row["reason"]
    assert a["status"] == "fail"


def test_prior_run_change_above_ten_percent_flags_unless_new_filing():
    flagged = engine_api.audit_checks(
        {"erp_engine": _eng(120.0), "prior_run": {"price": 100.0, "new_filing": False}}
    )
    assert _rows(flagged)["prior_run"]["status"] == "flag"
    explained = engine_api.audit_checks(
        {"erp_engine": _eng(120.0), "prior_run": {"price": 100.0, "new_filing": True}}
    )
    assert _rows(explained)["prior_run"]["status"] == "pass"
    assert explained["status"] == "ok"


def test_missing_prior_and_oracle_are_unavailable_not_failures():
    a = engine_api.audit_checks(
        {"erp_engine": _eng(100.0), "dcf_core": None, "belief": None, "prior_run": None}
    )
    assert {
        _rows(a)[k]["status"] for k in ("oracle", "belief_median", "prior_run")
    } == {"unavailable"}
    assert a["status"] == "ok"


def test_engine_error_is_incomplete_and_skips_comparisons():
    a = engine_api.audit_checks(
        {
            "erp_engine": {"error": "ValueError: x"},
            "dcf_core": _eng(99.0),
            "belief": {"p10": 1.0, "p50": 2.0, "p90": 3.0},
        }
    )
    assert _rows(a)["engine"]["status"] == "error"
    assert _rows(a)["engine"]["reason"] == "ValueError: x"
    assert _rows(a)["oracle"]["status"] == "unavailable"
    assert a["status"] == "incomplete"


def test_oracle_error_is_incomplete():
    a = engine_api.audit_checks(
        {"erp_engine": _eng(100.0), "dcf_core": {"error": "KeyError: 'x'"}}
    )
    assert _rows(a)["oracle"]["status"] == "error"
    assert a["status"] == "incomplete"
