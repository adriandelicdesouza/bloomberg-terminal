import numpy as np
import pandas as pd
from forex.research import explore as E


def walk(seed, n=40000, drift=0.0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2016-01-04", periods=n, freq="15min", tz="UTC")
    r = rng.normal(drift, 5e-4, n)
    return pd.Series(1.1 * np.exp(np.cumsum(r)), index=idx)


def test_selection_never_sees_holdout(monkeypatch):
    close = walk(1)
    seen = []
    orig = E.score

    def spy(close_, spec, lo, hi):
        seen.append((lo, hi))
        return orig(close_, spec, lo, hi)

    monkeypatch.setattr(E, "score", spy)
    tn, hs = close.index[30000], close.index[35000]
    spec = E.run(close, 4, tn, hs)
    # every scoring call during selection ends at or before the holdout start; one call is the holdout
    assert all(hi <= hs for lo, hi in seen[:-1])
    assert seen[-1][0] == hs and spec["holdout_read"] is True


def test_spec_computes_probability_and_roundtrips(tmp_path):
    close = walk(2)
    spec = E.run(close, 4, close.index[30000], close.index[35000])
    lp = E.latest_probability(close, spec)
    assert 0 < lp["p_up"] < 1 and lp["spec"] == E.spec_hash(spec)
    import json

    p = tmp_path / "spec.json"
    p.write_text(json.dumps(spec))
    back = json.loads(p.read_text())
    assert E.latest_probability(close, back)["p_up"] == lp["p_up"]


def test_noise_gives_no_holdout_skill():
    close = walk(3)
    spec = E.run(close, 4, close.index[30000], close.index[35000])
    assert spec["holdout"]["n"] > 200
    # random walk: holdout should not beat the base rate on both metrics by a meaningful margin
    h = spec["holdout"]
    assert h["logloss"] > h["logloss_base"] - 0.002
