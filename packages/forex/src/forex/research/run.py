"""research CLI: schedule | freeze | score | report"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from forex.fxdata import store

from . import ledger as L
from . import walkforward as W

SCORED_FROM_RUN = 2  # run 1 is a warm-up and is not counted


def load_cfg(p: str) -> dict:
    return json.loads(Path(p).read_text())


def check_coverage(df: pd.DataFrame, run: W.Run) -> None:
    months = pd.period_range(
        run.train_start, run.test_end - pd.Timedelta(days=1), freq="M"
    )
    have = set(df.index.tz_convert("UTC").to_period("M"))
    missing = [str(m) for m in months if m not in have]
    if missing:
        raise SystemExit(
            f"data incomplete for run {run.run}; missing months: {missing[:5]}{'...' if len(missing) > 5 else ''}"
        )


def parse_runs(s: str) -> list[int]:
    out: list[int] = []
    for part in s.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(prog="research")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("schedule")
    for name in ("freeze", "score", "report"):
        c = sp.add_parser(name)
        c.add_argument("--config", required=True)
        c.add_argument("--ledger", default=str(L.DEFAULT))
        if name == "score":
            c.add_argument("--runs", required=True)
    a = ap.parse_args()
    if a.cmd == "schedule":
        for r in W.schedule():
            print(r.run, r.train_start.date(), r.train_end.date(), r.test_end.date())
        return
    cfg, path = load_cfg(a.config), Path(a.ledger)
    if a.cmd == "freeze":
        print("frozen", L.freeze(cfg, path))
    elif a.cmd == "score":
        df = store.load_m15()
        runs = {r.run: r for r in W.schedule()}
        for k in parse_runs(a.runs):
            L.assert_can_score(cfg, k, path)
            check_coverage(df, runs[k])
            res = W.evaluate(df["close"], runs[k], cfg)
            L.record_score(cfg, res, path)
            print(
                "scored run",
                k,
                {
                    h: v.get("beats_both_baselines", v.get("skipped"))
                    for h, v in res["horizons"].items()
                },
            )
    elif a.cmd == "report":
        recs = [r for r in L.scores(cfg["name"], path) if r["run"] >= SCORED_FROM_RUN]
        for h in cfg["horizons"]:
            vals = [r["result"]["horizons"].get(h, {}) for r in recs]
            beats = sum(bool(v.get("beats_both_baselines")) for v in vals)
            print(
                f"{h}: {beats}/{len(vals)} scored runs beat both baselines (bar: 14/20)"
            )


if __name__ == "__main__":
    main()
