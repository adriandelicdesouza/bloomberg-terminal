"""Unit tests for the XBRL restatement detector (#748); no database needed."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from types import SimpleNamespace

from app.api import sec_restatements as sr
from app.api.routers import val

END = dt.date(2025, 12, 31)
START = dt.date(2025, 1, 1)


def _pair(acc, form, filed, value, *, tag="Revenues", dim=None, start=START, id_=1):
    fact = SimpleNamespace(
        id=id_,
        taxonomy="us-gaap",
        tag=tag,
        unit="USD",
        period_start=start,
        period_end=END,
        value=D(value),
        dimension=dim,
        retrieved_at=dt.datetime(2026, 2, 1, tzinfo=dt.UTC),
    )
    filing = SimpleNamespace(
        accession=acc, form=form, filed_date=filed, url=f"https://sec/{acc}"
    )
    return fact, filing


def test_compare_threshold_is_strictly_over_one_percent() -> None:
    assert sr.compare(D(100), D(101))[3] is False  # exactly 1% is not material
    assert sr.compare(D(100), D("101.000001"))[3] is True
    assert sr.compare(D(100), D(95))[1] == D("-5.0000")


def test_compare_sign_flip_and_zero_prior() -> None:
    delta, pct, flip, material = sr.compare(D("-1000000"), D("1"))
    assert flip and material and delta == D("1000001")
    delta, pct, flip, material = sr.compare(D(0), D(5))
    assert pct is None and material and not flip


def test_detect_orders_by_filed_date_and_keeps_provenance() -> None:
    rows = [
        _pair("B", "10-K/A", dt.date(2026, 5, 1), "1050", id_=2),
        _pair("A", "10-K", dt.date(2026, 2, 1), "1000", id_=1),
    ]
    (r,) = sr.detect(rows)
    assert (r.prior_accession, r.new_accession) == ("A", "B")
    assert r.delta == D(50) and r.pct_change == D("5.0000") and r.material
    d = r.as_dict()
    assert d["prior"]["url"] == "https://sec/A" and d["new"]["form"] == "10-K/A"
    assert d["source"] and d["as_of"]


def test_detect_skips_unchanged_dimensioned_and_non_periodic() -> None:
    rows = [
        _pair("A", "10-K", dt.date(2026, 2, 1), "1000"),
        _pair("B", "10-Q", dt.date(2026, 5, 1), "1000", id_=2),
        _pair("C", "8-K", dt.date(2026, 6, 1), "5", id_=3),
        _pair("D", "10-K/A", dt.date(2026, 7, 1), "9", id_=4, dim="Seg"),
    ]
    assert sr.detect(rows) == []


def test_detect_chains_and_flags_immaterial() -> None:
    rows = [
        _pair("A", "10-K", dt.date(2026, 2, 1), "1000", id_=1),
        _pair("B", "10-Q", dt.date(2026, 5, 1), "1005", id_=2),
        _pair("C", "10-K/A", dt.date(2026, 8, 1), "1200", id_=3),
    ]
    out = {r.new_accession: r for r in sr.detect(rows)}
    assert out["B"].material is False
    assert out["C"].material is True and out["C"].prior_accession == "B"


def test_detect_does_not_match_different_periods() -> None:
    rows = [
        _pair("A", "10-K", dt.date(2026, 2, 1), "1000"),
        _pair(
            "B", "10-Q", dt.date(2026, 5, 1), "10", id_=2, start=dt.date(2025, 10, 1)
        ),
    ]
    assert sr.detect(rows) == []


def test_val_restatement_row_na_without_session() -> None:
    row = val._restatement_row(None, 1, "2026-01-01")
    assert row["key"] == "xbrl_restatements" and row["status"] == "N/A"
