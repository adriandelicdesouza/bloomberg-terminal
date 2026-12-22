# ruff: noqa: E501 (docstrings and provenance strings read better unwrapped)
"""Pure-function tests for the valuation accuracy harness. No network."""

from __future__ import annotations

import importlib.util
from decimal import Decimal as D
from pathlib import Path

import pytest

_PATH = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "research"
    / "valuation_accuracy.py"
)
_spec = importlib.util.spec_from_file_location("valuation_accuracy", _PATH)
va = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(va)


def test_sic_division_uses_major_group():
    assert va.sic_division(3571) == "manufacturing"
    assert va.sic_division(6022) == "finance"
    assert va.sic_division(7372) == "services"
    assert va.sic_division(100) == "agriculture"
    assert va.sic_division(None) == "unclassified"
    assert va.sic_division(9995) == "public_admin"


def test_select_batch_is_deterministic_and_spreads_divisions():
    cands = [
        {"cik": i, "division": d}
        for i, d in enumerate(["a"] * 20 + ["b"] * 3 + ["c"] * 10)
    ]
    first = va.select_batch(cands, 12, "seed")
    again = va.select_batch(list(reversed(cands)), 12, "seed")
    assert [c["cik"] for c in first] == [c["cik"] for c in again]
    counts = {d: sum(1 for c in first if c["division"] == d) for d in "abc"}
    assert counts["b"] == 3  # the small division is taken in full, not crowded out
    assert sum(counts.values()) == 12


def test_select_batch_returns_fewer_when_pool_is_small():
    cands = [{"cik": 1, "division": "a"}, {"cik": 2, "division": "a"}]
    assert len(va.select_batch(cands, 10, "s")) == 2


def test_holdout_split_is_disjoint_and_complete():
    tickers = [f"T{i}" for i in range(7)]
    tuning, holdout = va.holdout_split(tickers, "seed")
    assert len(tuning) == 3 and len(holdout) == 4
    assert set(tuning).isdisjoint(holdout)
    assert set(tuning) | set(holdout) == set(tickers)
    assert va.holdout_split(tickers, "seed") == (tuning, holdout)


def test_abs_pct_error_and_median():
    assert va.abs_pct_error(D("120"), D("100")) == D("0.2")
    assert va.abs_pct_error(D("80"), D("100")) == D("0.2")
    with pytest.raises(ValueError):
        va.abs_pct_error(D("1"), D("0"))
    pairs = [(D("120"), D("100")), (D("80"), D("100")), (D("150"), D("100"))]
    assert va.median_abs_pct_error(pairs) == D("0.2")


def test_median_skips_missing_and_returns_none_when_empty():
    pairs = [(None, D("100")), (D("90"), None), (D("110"), D("100"))]
    assert va.median_abs_pct_error(pairs) == D("0.1")
    assert va.median_abs_pct_error([(None, None)]) is None


def test_choose_assumption_set_ignores_unscored_and_breaks_ties_by_name():
    assert va.choose_assumption_set({"b": D("0.2"), "a": D("0.2")}) == "a"
    assert va.choose_assumption_set({"x": None, "y": D("0.5")}) == "y"
    assert va.choose_assumption_set({"x": None}) is None


def test_holdout_report_uses_usable_pairs_only():
    holdout = {
        "best": [(D("110"), D("100")), (None, D("100"))],
        "base": [(D("150"), D("100")), (D("130"), D("100"))],
    }
    out = va.evaluate_holdout("best", "base", holdout)
    assert out["chosen_holdout_n"] == 1
    assert out["chosen_holdout_median_abs_pct_error"] == "0.1"
    assert out["baseline_holdout_median_abs_pct_error"] == "0.4"


def test_unavailable_field_needs_reason_and_available_needs_provenance():
    rec = va.make_field(
        None, source=None, retrieved_at=None, as_of=None, unavailable_reason="x"
    )
    assert rec == {"status": "unavailable", "reason": "x"}
    with pytest.raises(ValueError):
        va.make_field(
            None, source=None, retrieved_at=None, as_of=None, unavailable_reason=None
        )
    with pytest.raises(ValueError):
        va.make_field(
            D("1"), source="s", retrieved_at=None, as_of="d", unavailable_reason=None
        )
    ok = va.make_field(
        D("1.5"), source="s", retrieved_at="t", as_of="d", unavailable_reason=None
    )
    assert ok["status"] == "available" and ok["value"] == "1.5" and ok["source"] == "s"


CSV = """ticker,source,retrieved_at,as_of,price_target_consensus,eps_fy1_consensus,revenue_fy1_consensus,analyst_count
abc,vendor X,2026-12-22T00:00:00Z,2026-12-21,120.5,,,12
"""


def test_street_csv_import_keeps_provenance_and_marks_blanks():
    parsed = va.parse_street_csv(CSV)
    rec = parsed["ABC"]
    assert rec["price_target_consensus"]["status"] == "available"
    assert rec["price_target_consensus"]["source"] == "vendor X"
    assert rec["eps_fy1_consensus"] == {
        "status": "unavailable",
        "reason": "blank in import",
    }
    assert rec["analyst_count"]["value"] == "12"


def test_street_csv_rejects_bad_rows():
    with pytest.raises(ValueError):
        va.parse_street_csv("ticker,source,retrieved_at\nA,s,t\n")
    with pytest.raises(ValueError):
        va.parse_street_csv(
            "ticker,source,retrieved_at,as_of,analyst_count\nA,s,t,d,1.5\n"
        )


def test_street_status_marks_everything_unavailable_without_import():
    batch = {"seed": "s", "members": [{"ticker": "AAA", "split": "tuning"}]}
    status = va.street_status(batch, None)
    assert status["available_fields"] == 0
    row = status["rows"][0]["street"]["price_target_consensus"]
    assert row["status"] == "unavailable" and "No free" in row["reason"]
