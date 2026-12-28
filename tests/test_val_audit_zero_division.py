"""audit() must not divide by zero when the engine or prior value is 0 (#741)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from types import SimpleNamespace

from app.api.routers import val
from app.api.valuation.service import Bundle


def _bundle(fair: D, prior_ps: D | None) -> Bundle:
    now = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    res = SimpleNamespace(
        per_share=SimpleNamespace(value=fair),
        sum_pv_flows=D(1),
        pv_terminal=D(1),
        validation=SimpleNamespace(checks=[]),
    )
    belief = SimpleNamespace(p10=D(-1), p50=D(5), p90=D(10))
    prior = (
        None
        if prior_ps is None
        else SimpleNamespace(per_share=prior_ps, run_ts=now, inputs={"accessions": []})
    )
    return Bundle(
        instrument=None,
        assumptions=SimpleNamespace(flags=[]),
        result=res,
        belief=belief,
        run=SimpleNamespace(run_ts=now),
        prior=prior,
        accessions=[],
        today=now.date(),
    )


def _rows(monkeypatch, b: Bundle) -> dict:
    monkeypatch.setattr(val, "_bundle", lambda session, iid: b)
    out = val.audit(1, None)
    body = out.value if hasattr(out, "value") else out["value"]
    return {r["key"]: r for r in body["rows"]}


def test_audit_fair_zero_belief_delta_is_none(monkeypatch) -> None:
    rows = _rows(monkeypatch, _bundle(D(0), D(10)))
    assert rows["belief_median"]["delta_vs_engine"] is None


def test_audit_prior_zero_is_unflagged_without_delta(monkeypatch) -> None:
    rows = _rows(monkeypatch, _bundle(D(10), D(0)))
    assert rows["prior"]["delta_vs_engine"] is None
    assert rows["prior"]["status"] == "PASS"


def test_audit_nonzero_still_has_deltas(monkeypatch) -> None:
    rows = _rows(monkeypatch, _bundle(D(10), D(5)))
    assert rows["belief_median"]["delta_vs_engine"] is not None
    assert rows["prior"]["delta_vs_engine"] is not None
