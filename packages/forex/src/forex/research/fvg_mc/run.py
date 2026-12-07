"""fvg_mc CLI: freeze | score | project

freeze   record the config in the ledger (required before scoring)
score    evaluate the sealed block once, record it, write reports/fvg_mc/eval_report.html
project  write the forward projection from the newest bar, reports/fvg_mc/latest_projection.html
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from forex.fxdata import store
from forex.paths import PKG_ROOT as ROOT
from forex.research import ledger as L

from . import mc as M
from . import report as R
from . import signals as S

OUT = ROOT / "reports" / "fvg_mc"
DEFAULT_CFG = ROOT / "config" / "fvg_mc_stage1.json"


def check_test_coverage(df: pd.DataFrame, cfg: dict) -> None:
    if df.empty or df.index.min() >= pd.Timestamp(
        cfg["test_start"], tz="UTC"
    ) - pd.Timedelta(days=30):
        raise SystemExit(
            f"not enough history before {cfg['test_start']}; data starts {df.index.min()}"
        )
    end = (pd.Timestamp(cfg["test_end"]) - pd.Timedelta(days=1)).strftime("%Y-%m")
    months = pd.period_range(cfg["test_start"][:7], end, freq="M")
    have = set(df.index.tz_convert("UTC").to_period("M"))
    missing = [str(m) for m in months if m not in have]
    if missing:
        raise SystemExit(f"data incomplete for test block; missing months: {missing}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="fvg_mc")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("freeze", "score", "project"):
        c = sp.add_parser(name)
        c.add_argument("--config", default=str(DEFAULT_CFG))
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text())
    cfg_hash = L.config_hash(cfg)

    if a.cmd == "freeze":
        print("frozen", L.freeze(cfg))
        return

    df = store.load_m15()
    if df.empty:
        raise SystemExit("no 15m data in data/m15")
    state = S.state(
        df,
        k=cfg["swing_k"],
        atr_len=cfg["atr_len"],
        min_atr=cfg["fvg_min_atr"],
        lookback=cfg["fvg_lookback"],
    )
    OUT.mkdir(parents=True, exist_ok=True)

    if a.cmd == "score":
        if any(r["run"] == cfg["run"] for r in L.scores(cfg["name"])):
            print(
                "run",
                cfg["run"],
                "already scored; block is spent. Report:",
                OUT / "eval_report.html",
            )
            return
        L.assert_can_score(cfg, cfg["run"])  # refuses if the config is not frozen
        check_test_coverage(df, cfg)
        res, samples, meta = M.evaluate(df["close"], state, cfg)
        L.record_score(cfg, res)
        path = OUT / "eval_report.html"
        path.write_text(
            R.eval_page(cfg, res, samples, meta, cfg_hash), encoding="utf-8"
        )
        print(
            "scored run",
            cfg["run"],
            {h: v["beats_both_baselines"] for h, v in res["horizons"].items()},
        )
        print("report", path)
    elif a.cmd == "project":
        latest = M.project_latest(df["close"], state, cfg)
        path = OUT / "latest_projection.html"
        path.write_text(
            R.projection_page(cfg, latest, df["close"], cfg_hash), encoding="utf-8"
        )
        print(
            "as of", latest["as_of"], "price", round(latest["price"], 5), "report", path
        )


if __name__ == "__main__":
    main()
