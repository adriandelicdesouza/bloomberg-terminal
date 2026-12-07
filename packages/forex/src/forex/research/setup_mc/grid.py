"""Exploration grid: entry strictness x exit timing, measured in-sample on an exploration window.

EXPLORATORY ONLY. The window (2023-03-02 to 2023-08-01) sits before run 16's sealed test block and is never
scored. Nothing here is written to the ledger. With 768 cells, the best one looks good by chance alone; any cell
worth keeping must be frozen as its own stage and scored on an unspent block before it means anything.
"""

from __future__ import annotations

import itertools
import json

import numpy as np
import pandas as pd

from forex.fxdata import store
from forex.paths import PKG_ROOT as ROOT
from forex.research.fvg_mc import report as FR

from . import engine as E

OUT = ROOT / "reports" / "setup_grid"
BASE = json.loads((ROOT / "config" / "setup_mc_stage2.json").read_text())
WINDOW = ("2023-03-02", "2023-08-01")

ENTRY = {
    "fvg_min_atr": [0.0, 0.25, 0.5, 1.0],
    "ob_overlap_frac": [0.0, 0.5, 1.0],
    "prev_day_breakout": [False, True],
}
EXIT = {
    "exit_bos_lookback": [3, 5, 10, 20],
    "max_hold_bars": [16, 48, 96, 384],
    "exit_on_invalidation": [True, False],
}


def grid():
    keys = list(ENTRY) + list(EXIT)
    for vals in itertools.product(*ENTRY.values(), *EXIT.values()):
        yield dict(zip(keys, vals, strict=False))


def run_cell(df: pd.DataFrame, params: dict) -> dict:
    cfg = {**BASE, **params}
    rets = np.array([t["ret"] for t in E.run(df, cfg)["trades"]])
    if len(rets) == 0:
        return {
            **params,
            "n": 0,
            "mean": np.nan,
            "total": 0.0,
            "hit": np.nan,
            "max_dd": 0.0,
        }
    eq = np.cumsum(rets)
    return {
        **params,
        "n": int(len(rets)),
        "mean": float(rets.mean()),
        "total": float(rets.sum()),
        "hit": float((rets > 0).mean()),
        "max_dd": float((np.maximum.accumulate(eq) - eq).max()),
    }


def correlations(res: pd.DataFrame) -> pd.DataFrame:
    X = res[res["n"] > 0].copy()
    X["prev_day_breakout"] = X["prev_day_breakout"].astype(int)
    X["exit_on_invalidation"] = X["exit_on_invalidation"].astype(int)
    rows = []
    for c in list(ENTRY) + list(EXIT) + ["n"]:
        rows.append(
            {
                "setting": c,
                "pearson_mean": X[c].corr(X["mean"]),
                "spearman_mean": X[c].corr(X["mean"], method="spearman"),
                "pearson_total": X[c].corr(X["total"]),
                "spearman_total": X[c].corr(X["total"], method="spearman"),
            }
        )
    return pd.DataFrame(rows)


def _scatter(res: pd.DataFrame, w=460, h=260, pad=30) -> str:
    X = res[res["n"] > 0]
    xs, ys = X["n"].to_numpy(float), X["mean"].to_numpy(float) * 1e4
    x0, x1 = xs.min(), xs.max() or 1
    y0, y1 = min(ys.min(), 0), max(ys.max(), 0)
    span = (y1 - y0) or 1.0
    dots = []
    for x, y in zip(xs, ys, strict=False):
        px = pad + (x - x0) / ((x1 - x0) or 1) * (w - 2 * pad)
        py = h - pad - (y - y0) / span * (h - 2 * pad)
        dots.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="2.5" fill="#3b82f6" fill-opacity="0.5"/>'
        )
    zero = h - pad - (0 - y0) / span * (h - 2 * pad)
    svg = (
        f'<svg viewBox="0 0 {w} {h}" width="100%"><line x1="{pad}" x2="{w - pad}" y1="{zero:.1f}" '
        f'y2="{zero:.1f}" stroke="#999" stroke-dasharray="2 2"/>{"".join(dots)}</svg>'
    )
    return f"<figure>{svg}<figcaption>Each dot is one cell: trades (x) against mean trade in bp (y). Dashed line: zero.</figcaption></figure>"


def _hist(res: pd.DataFrame, w=460, h=260, pad=30, bins=30) -> str:
    v = res.loc[res["n"] > 0, "mean"].to_numpy(float) * 1e4
    counts, edges = np.histogram(v, bins=bins)
    top = counts.max() or 1
    bw = (w - 2 * pad) / bins
    bars = []
    for i, c in enumerate(counts):
        bh = (h - 2 * pad) * c / top
        bars.append(
            f'<rect x="{pad + i * bw:.1f}" y="{h - pad - bh:.1f}" width="{bw - 1:.1f}" height="{bh:.1f}" '
            f'fill="{"#0a7d33" if edges[i] >= 0 else "#b3261e"}" fill-opacity="0.5"/>'
        )
    z = pad + (0 - edges[0]) / ((edges[-1] - edges[0]) or 1) * (w - 2 * pad)
    svg = (
        f'<svg viewBox="0 0 {w} {h}" width="100%">{"".join(bars)}'
        f'<line x1="{z:.1f}" x2="{z:.1f}" y1="{pad}" y2="{h - pad}" stroke="#333" stroke-dasharray="2 2"/></svg>'
    )
    return f"<figure>{svg}<figcaption>Distribution of cell mean trade (bp). Green: positive, red: negative.</figcaption></figure>"


def _table(df: pd.DataFrame) -> str:
    head = "".join(f"<th>{c}</th>" for c in df.columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{v}</td>" for v in r) + "</tr>"
        for r in df.itertuples(index=False)
    )
    return f"<table><tr>{head}</tr>{body}</table>"


def build_report(res: pd.DataFrame, bars: int) -> str:
    ok = res[res["n"] >= 30].copy()
    ok["mean_bp"] = (ok["mean"] * 1e4).round(2)
    ok["total_bp"] = (ok["total"] * 1e4).round(1)
    cols = list(ENTRY) + list(EXIT) + ["n", "mean_bp", "total_bp", "hit"]
    corr = correlations(res)
    for c in ("pearson_mean", "spearman_mean", "pearson_total", "spearman_total"):
        corr[c] = corr[c].round(3)

    def q(s):
        return [round(float(v), 3) for v in s.quantile([0.05, 0.5, 0.95])]

    top_mean = ok.sort_values("mean", ascending=False).head(10)[cols]
    top_total = ok.sort_values("total", ascending=False).head(10)[cols]
    body = f"""
<h1>Setup grid: entry strictness x exit timing</h1>
<div class="note"><b>Exploratory, not evidence.</b> {len(res)} cells, measured in-sample on
{WINDOW[0]} to {WINDOW[1]} ({bars:,} bars). This window is before run 16's sealed block and was not scored. Nothing
is recorded in the ledger. Across this many cells, the best one looks good by chance alone. Correlations below
describe this window; they are not a test of any setting.</div>
<h2>Correlation of each setting with mean and total return</h2>
<p>Pearson and Spearman, across cells with at least one trade. Values near 0 mean the setting barely matters here.</p>
{_table(corr)}
<h2>Distribution across cells</h2>
<table>
<tr><th>Cells with trades</th><td>{int((res["n"] > 0).sum())} of {len(res)}</td></tr>
<tr><th>Cells with at least 30 trades</th><td>{len(ok)}</td></tr>
<tr><th>Share of cells with positive mean trade</th><td>{(ok["mean"] > 0).mean():.1%} (of cells with 30+ trades)</td></tr>
<tr><th>Mean trade, 5 / 50 / 95 % (bp)</th><td>{[round(v * 1e4, 2) for v in ok["mean"].quantile([0.05, 0.5, 0.95])]}</td></tr>
<tr><th>Total return, 5 / 50 / 95 % (bp)</th><td>{[round(v * 1e4, 1) for v in ok["total"].quantile([0.05, 0.5, 0.95])]}</td></tr>
</table>
<div class="grid">{_scatter(res)}{_hist(res)}</div>
<h2>Top 10 cells by mean trade (30+ trades)</h2>
{_table(top_mean)}
<h2>Top 10 cells by total return (30+ trades)</h2>
{_table(top_total)}
<h2>How to read this</h2>
<ul>
<li>Pick any cell here and it's an in-sample number. Its apparent edge will shrink on fresh data.</li>
<li>The grid found what the window happened to reward. A setting with a strong correlation here is a hypothesis to freeze
and test, not a finding.</li>
<li>To test a cell honestly: freeze it as a new stage and score it on run 16 or 17. Each can be scored once, and both are
the last unspent blocks before the holdout.</li>
</ul>
"""
    return FR._page("Setup grid (exploratory)", body)


def main() -> None:
    df = store.load_m15()
    dfw = df[
        (df.index >= pd.Timestamp(WINDOW[0], tz="UTC"))
        & (df.index < pd.Timestamp(WINDOW[1], tz="UTC"))
    ]
    rows = [run_cell(dfw, p) for p in grid()]
    res = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    res.to_csv(OUT / "grid_results.csv", index=False)
    (OUT / "grid_report.html").write_text(build_report(res, len(dfw)), encoding="utf-8")
    print(
        "cells",
        len(res),
        "with trades",
        int((res["n"] > 0).sum()),
        "report",
        OUT / "grid_report.html",
    )


if __name__ == "__main__":
    main()
