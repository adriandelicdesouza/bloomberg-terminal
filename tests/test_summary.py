import json

from fastapi.testclient import TestClient

from app import main
from research import ledger as L
from research import summary as S

CFG = json.loads(open("config/stage1.json").read())


def fake_result(run, beats, skipped=False):
    if skipped:
        hz = {"15m": {"skipped": "too few rows"}}
    else:
        hz = {"15m": {"beats_both_baselines": beats, "n_train": 1000, "n_test": 500, "base_rate_train": 0.5,
                      "scores": {"model": {"brier": 0.24, "logloss": 0.68}, "base_rate": {"brier": 0.25, "logloss": 0.69},
                                 "random_walk": {"brier": 0.25, "logloss": 0.69}},
                      "brier_skill_vs_base": 0.04, "beats_both_baselines": beats, "ece": 0.01,
                      "reliability": [{"bin": 5, "n": 10, "mean_p": 0.5, "freq": 0.5}],
                      "meters": [{"condition": "close>ema20", "n_true": 10, "p_up_true": 0.6, "n_false": 5, "p_up_false": 0.4, "edge": 0.2}]}}
    return {"run": run, "train": ["a", "b"], "test": ["2020-01-01", "2020-07-01"], "horizons": hz}


def test_empty_ledger_is_not_frozen(tmp_path):
    s = S.summarize(CFG, tmp_path / "runs.jsonl")
    assert s["frozen"] is False and s["runs"] == [] and s["latest"] is None
    assert s["bars"]["15m"] == {"beats": 0, "scored": 0, "bar": 14}


def test_summary_counts_and_is_read_only(tmp_path):
    p = tmp_path / "runs.jsonl"
    L.freeze(CFG, p)
    for run, beats, skip in [(1, True, False), (2, True, False), (3, False, False), (4, True, True)]:
        L._append(p, {"type": "score", "stage": CFG["name"], "hash": L.config_hash(CFG), "run": run,
                      "result": fake_result(run, beats, skip), "at": "x"})
    before = p.read_text()
    s = S.summarize(CFG, p)
    assert p.read_text() == before  # read-only
    assert s["frozen"] is True
    assert [r["run"] for r in s["runs"]] == [1, 2, 3, 4]
    # run 1 is warm-up: counted runs are 2, 3, 4(skipped)
    assert s["bars"]["15m"] == {"beats": 1, "scored": 3, "bar": 14}
    assert s["runs"][3]["horizons"]["15m"] == {"skipped": "too few rows"}
    assert s["latest"]["run"] == 4
    assert s["runs"][2]["horizons"]["1h"] == {"skipped": "not scored"}  # missing horizon does not crash


def test_api_route(tmp_path, monkeypatch):
    p = tmp_path / "runs.jsonl"
    L.freeze(CFG, p)
    monkeypatch.setattr(L, "DEFAULT", p)
    cl = TestClient(main.app)
    d = cl.get("/api/research").json()
    assert d["stage"] == CFG["name"] and d["frozen"] is True and d["runs"] == []
    assert cl.get("/research").status_code == 200
