"""Read-only summary of the ledger for the success-meter page. Never writes to the ledger."""

from __future__ import annotations

from pathlib import Path

from . import ledger as L

BAR_RUNS = 14  # pre-registered: beat both baselines in at least 14 of 20 scored runs
SCORED_FROM_RUN = 2  # run 1 is warm-up


def summarize(cfg: dict, path: Path = L.DEFAULT) -> dict:
    h_cfg = L.config_hash(cfg)
    recs = L._read(path)
    frozen = any(r["type"] == "freeze" and r["hash"] == h_cfg for r in recs)
    scores = sorted(
        (r for r in recs if r["type"] == "score" and r["stage"] == cfg["name"]),
        key=lambda r: r["run"],
    )
    runs = []
    for r in scores:
        res = r["result"]
        hz = {}
        for h in cfg["horizons"]:
            v = res["horizons"].get(h, {})
            if not v:
                hz[h] = {"skipped": "not scored"}
                continue
            if "skipped" in v:
                hz[h] = {"skipped": v["skipped"]}
                continue
            hz[h] = {
                "beats": bool(v["beats_both_baselines"]),
                "n_test": v["n_test"],
                "brier_skill": v["brier_skill_vs_base"],
                "ece": v["ece"],
                "logloss": v["scores"]["model"]["logloss"],
                "logloss_base": v["scores"]["base_rate"]["logloss"],
            }
        runs.append({"run": r["run"], "test": res["test"], "horizons": hz})
    counted = [r for r in scores if r["run"] >= SCORED_FROM_RUN]
    bars = {}
    for h in cfg["horizons"]:
        beats = sum(
            bool(r["result"]["horizons"].get(h, {}).get("beats_both_baselines"))
            for r in counted
        )
        bars[h] = {"beats": beats, "scored": len(counted), "bar": BAR_RUNS}
    latest = scores[-1] if scores else None
    detail = None
    if latest:
        detail = {"run": latest["run"], "horizons": {}}
        for h in cfg["horizons"]:
            v = latest["result"]["horizons"].get(h, {})
            if "meters" in v:
                detail["horizons"][h] = {
                    "meters": v["meters"],
                    "reliability": v["reliability"],
                }
    return {
        "stage": cfg["name"],
        "hash": h_cfg,
        "frozen": frozen,
        "runs": runs,
        "bars": bars,
        "latest": detail,
    }
