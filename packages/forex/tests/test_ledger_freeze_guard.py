"""The ledger refuses to score a config that was never frozen (D11, #96)."""

import pytest
from forex.research import ledger as L


def test_score_refused_without_freeze(tmp_path):
    path = tmp_path / "runs.jsonl"
    cfg = {"name": "stage_x", "window": 10}
    with pytest.raises(L.LedgerError, match="not frozen"):
        L.assert_can_score(cfg, 1, path=path)


def test_score_allowed_after_freeze(tmp_path):
    path = tmp_path / "runs.jsonl"
    cfg = {"name": "stage_x", "window": 10}
    L.freeze(cfg, path=path)
    L.assert_can_score(cfg, 1, path=path)
