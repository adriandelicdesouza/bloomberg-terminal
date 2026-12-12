"""Rescore step of revalue_rescore (#140) with a fake bundle and a stub session.

No database, no network: the session only answers the "already stored?" lookups and
collects added rows; stored closes come from a patched ``closes``.
"""

import datetime as dt
from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest

from app.api.db.models_val import Audit, Score
from app.api.valuation.assumptions import Unavailable
from app.worker import rescore, revalue


class StubSession:
    def __init__(self, existing=None):
        self.existing = list(existing or [])  # values returned by scalar(), in order
        self.added = []
        self.commits = 0
        self.rollbacks = 0

    def scalar(self, _stmt):
        return self.existing.pop(0) if self.existing else None

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def bundle(*, belief=True, prior=None, flags=(), terminal=D("60"), price=D("100")):
    result = NS(
        per_share=NS(value=D("120")),
        pv_terminal=terminal,
        sum_pv_flows=D("100") - terminal,
        validation=NS(checks=[]),
    )
    return NS(
        instrument=NS(id=7),
        run=NS(id=11, input_hash="abc"),
        result=result,
        belief=NS(p10=D("90"), p50=D("115"), p90=D("140")) if belief else None,
        prior=prior,
        accessions=["a1"],
        assumptions=NS(price=price, flags=list(flags)),
    )


@pytest.fixture(autouse=True)
def _closes(monkeypatch):
    monkeypatch.setattr(rescore, "closes", lambda *_a, **_k: [D("100")] * 10)


def test_audit_row_records_checks_and_passes():
    row = rescore.audit_row(StubSession(), bundle())
    assert isinstance(row, Audit)
    assert row.valuation_run_id == 11 and row.engine_value == D("120")
    assert row.oracle_value is None  # dcf_core is a test oracle only
    assert row.geometry_median == D("115")
    assert row.checks["belief_median"]["pass"] is True
    assert row.checks["terminal_share"]["pass"] is True
    assert row.passed is True
    assert row.gaps["oracle"] is None


def test_audit_row_fails_on_high_terminal_share_and_default_input():
    row = rescore.audit_row(
        StubSession(), bundle(terminal=D("90"), flags=["beta_default"])
    )
    assert row.checks["terminal_share"]["pass"] is False
    assert row.checks["input_beta_default"]["pass"] is False
    assert row.passed is False


def test_audit_row_prior_change_flagged_without_new_filing():
    prior = NS(per_share=D("60"), inputs={"accessions": ["a1"]})
    row = rescore.audit_row(StubSession(), bundle(prior=prior))
    assert row.prior_value == D("60")
    assert row.checks["prior"]["pass"] is False  # +100%, same filings
    new_filing = NS(per_share=D("60"), inputs={"accessions": ["old"]})
    row = rescore.audit_row(StubSession(), bundle(prior=new_filing))
    assert row.checks["prior"]["pass"] is True


def test_audit_row_without_belief_or_prior_leaves_those_checks_out():
    row = rescore.audit_row(StubSession(), bundle(belief=False))
    assert "belief_median" not in row.checks and "prior" not in row.checks
    assert row.geometry_median is None


def test_audit_row_none_when_run_already_audited():
    assert rescore.audit_row(StubSession(existing=[99]), bundle()) is None


def test_score_row_scores_available_families_and_marks_others_missing():
    row = rescore.score_row(StubSession(), bundle())
    assert isinstance(row, Score)
    assert row.family_scores["valuation"] is not None
    assert row.family_scores["belief"] is not None
    assert row.family_scores["trend"] is None  # 10 closes < 200
    assert row.family_scores["momentum"] is None
    assert row.scorer_version == rescore.SCORER_VERSION
    assert row.verdict and len(row.inputs_hash) == 64


def test_score_row_without_price_has_no_valuation_family():
    row = rescore.score_row(StubSession(), bundle(price=None))
    assert "valuation" not in row.family_scores
    assert row.verdict == "INSUFFICIENT DATA"


def test_score_row_none_when_inputs_hash_already_stored():
    assert rescore.score_row(StubSession(existing=[5]), bundle()) is None


def test_rescore_adds_both_rows_then_nothing_on_rerun():
    s = StubSession()
    assert rescore.rescore(s, bundle()) == {"audits": 1, "scores": 1}
    assert len(s.added) == 2
    # Second pass: both lookups find the stored rows.
    again = StubSession(existing=[1, 2])
    assert rescore.rescore(again, bundle()) == {"audits": 0, "scores": 0}
    assert again.added == []


# ---------------------------------------------------------- _rescore_universe


def _patch_universe(monkeypatch, names):
    monkeypatch.setattr(
        revalue, "_equities", lambda _s, _only: [NS(id=i, name=n) for i, n in names]
    )
    monkeypatch.setattr(rescore, "trigger_for", lambda *_a: "nightly")


def test_rescore_universe_counts_valued_names(monkeypatch):
    _patch_universe(monkeypatch, [(1, "A"), (2, "B")])
    monkeypatch.setattr(revalue, "get_bundle", lambda *_a, **_k: bundle())
    monkeypatch.setattr(rescore, "rescore", lambda *_a: {"audits": 1, "scores": 0})
    s = StubSession()
    out = revalue._rescore_universe(s, {}, dt.date(2026, 12, 7), None)
    assert out == {"valued": 2, "audits": 2, "scores": 0, "unavailable": 0}
    assert s.commits == 2 and s.rollbacks == 0


def test_rescore_universe_flags_failures_and_continues(monkeypatch):
    _patch_universe(monkeypatch, [(1, "A"), (2, "B"), (3, "C")])
    flags = []
    monkeypatch.setattr(
        revalue, "_flag", lambda _s, run, iid, flag, detail: flags.append((iid, detail))
    )

    def fake_bundle(_s, inst, _now, trigger):
        if inst.id == 1:
            raise Unavailable("no CIK")
        if inst.id == 2:
            raise RuntimeError("boom")
        return bundle()

    monkeypatch.setattr(revalue, "get_bundle", fake_bundle)
    monkeypatch.setattr(rescore, "rescore", lambda *_a: {"audits": 1, "scores": 1})
    s = StubSession()
    out = revalue._rescore_universe(s, {}, dt.date(2026, 12, 7), 5)
    assert out == {"valued": 1, "audits": 1, "scores": 1, "unavailable": 2}
    assert s.rollbacks == 2
    assert flags[0][0] == 1 and "valuation unavailable: no CIK" in flags[0][1]
    assert flags[1][0] == 2 and "failed: boom" in flags[1][1]
