"""Winners vs losers: which entry conditions differ between winning and losing setup trades.

Descriptive and post-hoc. It uses trades from blocks that were already scored, so every difference is a hypothesis.
A filter built from these numbers can only be tested on data no stage has seen.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from forex.fxdata import store
from forex.paths import PKG_ROOT as ROOT
from forex.research import ledger as L
from forex.research.fvg_mc import report as FR
from forex.research.fvg_mc import signals as S

from . import engine as E

OUT = ROOT / "reports" / "setup_diagnostics"
STAGES = [
    1,
    2,
    3,
    5,
]  # scored, non-inverted stages (stage 4 takes the opposite side, so it is kept out)
NUM = ["fvg_atr", "ob_atr", "ob_age", "fvg_age", "vol_bp", "er96", "pdist", "hold_bars"]
LABEL = {
    "fvg_atr": "FVG size / ATR",
    "ob_atr": "order block size / ATR",
    "ob_age": "order block age (bars)",
    "fvg_age": "FVG age (bars)",
    "vol_bp": "ATR as bp of price",
    "er96": "efficiency ratio, 96 bars",
    "pdist": "entry beyond previous-day level, ATR",
    "hold_bars": "bars held",
}


def session(h: int) -> str:
    if h >= 21 or h < 7:
        return "Asia (21-07 UTC)"
    if h < 12:
        return "London (07-12 UTC)"
    return "New York (12-21 UTC)"


def stage_rows(df: pd.DataFrame, stage: int) -> list[dict]:
    cfg = json.loads((ROOT / "config" / f"setup_mc_stage{stage}.json").read_text())
    ts = pd.Timestamp(cfg["test_start"], tz="UTC")
    te = pd.Timestamp(cfg["test_end"], tz="UTC")
    dfv = df[(df.index >= ts - pd.Timedelta(days=cfg["warmup_days"])) & (df.index < te)]
    trades = [t for t in E.run(dfv, cfg)["trades"] if dfv.index[t["t_in"]] >= ts]
    recorded = L.scores(cfg["name"])[-1]["result"]["trades"]
    assert len(trades) == len(recorded), (stage, len(trades), len(recorded))
    assert np.allclose(
        [t["ret"] for t in trades], [r["ret"] for r in recorded], atol=1e-12
    )
    hi, lo, op, cl = (dfv[c].to_numpy(float) for c in ("high", "low", "open", "close"))
    a = S.atr(dfv, cfg["atr_len"]).to_numpy(float)
    pdh, pdl = E.prev_fxday_levels(dfv)
    rows = []
    for t in trades:
        i, d = t["t_in"], t["dir"]
        atr = a[i]
        path = np.abs(np.diff(cl[i - 96 : i + 1])).sum()
        er = abs(cl[i] - cl[i - 96]) / path if path > 0 else np.nan
        pd_level = (cl[i] - pdh[i]) if d > 0 else (pdl[i] - cl[i])
        h = dfv.index[i].hour
        rows.append(
            {
                "stage": stage,
                "dir": "long" if d > 0 else "short",
                "win": t["ret"] > 0,
                "ret_bp": t["ret"] * 1e4,
                "reason": t["reason"],
                "session": session(h),
                "weekday": dfv.index[i].day_name(),
                "fvg_atr": t["fvg_size"] / atr,
                "ob_atr": t["ob_size"] / atr,
                "ob_age": i - t["ob_born"],
                "fvg_age": i - t["fvg_born"],
                "vol_bp": atr / cl[i] * 1e4,
                "er96": er,
                "pdist": pd_level / atr,
                "hold_bars": t["t_out"] - t["t_in"],
            }
        )
    return rows


def perm_p(x: np.ndarray, y: np.ndarray, rng, n=5000) -> float:
    m = ~np.isnan(x)
    x, y = x[m], y[m]
    if y.sum() == 0 or y.sum() == len(y):
        return np.nan
    obs = x[y].mean() - x[~y].mean()
    null = np.empty(n)
    for k in range(n):
        yp = rng.permutation(y)
        null[k] = x[yp].mean() - x[~yp].mean()
    return float((np.abs(null) >= abs(obs)).mean())


def holm(ps: np.ndarray) -> np.ndarray:
    ps = np.asarray(ps, float)
    m = len(ps)
    order = np.argsort(np.where(np.isnan(ps), np.inf, ps))
    adj = np.full(m, np.nan)
    run = 0.0
    for rank, i in enumerate(order):
        if np.isnan(ps[i]):
            continue
        run = max(run, min(1.0, (m - rank) * ps[i]))
        adj[i] = run
    return adj


def build(df: pd.DataFrame) -> tuple[pd.DataFrame, str]:
    rows = []
    for s in STAGES:
        rows += stage_rows(df, s)
    T = pd.DataFrame(rows)
    rng = np.random.default_rng(5)
    y = T["win"].to_numpy(bool)
    num_rows = []
    for c in NUM:
        x = T[c].to_numpy(float)
        w, lo = x[y & ~np.isnan(x)], x[~y & ~np.isnan(x)]
        num_rows.append(
            {
                "feature": LABEL[c],
                "winners_mean": np.mean(w) if len(w) else np.nan,
                "losers_mean": np.mean(lo) if len(lo) else np.nan,
                "p_perm": perm_p(x, y, rng, 2000),
            }
        )
    num = pd.DataFrame(num_rows)
    num["p_holm"] = holm(num["p_perm"].to_numpy(float))
    num["diff"] = num["winners_mean"] - num["losers_mean"]
    return T, num


def cat_table(T: pd.DataFrame, col: str) -> pd.DataFrame:
    g = T.groupby(col).agg(
        trades=("win", "size"), win_rate=("win", "mean"), mean_bp=("ret_bp", "mean")
    )
    g["win_rate"] = g["win_rate"].map(lambda v: f"{v:.1%}")
    g["mean_bp"] = g["mean_bp"].round(2)
    return g.reset_index()


def page(T: pd.DataFrame, num: pd.DataFrame) -> str:
    n, wins = len(T), int(T["win"].sum())
    fmt = num.copy()
    for c in ("winners_mean", "losers_mean", "diff"):
        fmt[c] = fmt[c].round(3)
    fmt["p_perm"] = fmt["p_perm"].round(3)
    fmt["p_holm"] = fmt["p_holm"].round(3)
    fmt = fmt[["feature", "winners_mean", "losers_mean", "diff", "p_perm", "p_holm"]]

    def table(df):
        head = "".join(f"<th>{c}</th>" for c in df.columns)
        body = "".join(
            "<tr>" + "".join(f"<td>{v}</td>" for v in r) + "</tr>"
            for r in df.itertuples(index=False)
        )
        return f"<table><tr>{head}</tr>{body}</table>"

    body = f"""
<h1>Winning vs losing setup trades</h1>
<div class="note"><b>Descriptive and post-hoc.</b> Trades from stages {", ".join(map(str, STAGES))}, {n} in total,
{wins} winners ({wins / n:.1%}). All of these blocks were already scored, so every difference below is a
hypothesis. A filter built from it needs data no stage has seen.</div>
<h2>Entry conditions: winners vs losers</h2>
<p>Permutation test on the difference in means (2,000 shuffles). Holm adjusts for the eight comparisons.</p>
{table(fmt)}
<h2>Session</h2>{table(cat_table(T, "session"))}
<h2>Direction</h2>{table(cat_table(T, "dir"))}
<h2>Day of week</h2>{table(cat_table(T, "weekday"))}
<h2>Exit reason</h2>{table(cat_table(T, "reason"))}
<h2>Stage</h2>{table(cat_table(T, "stage"))}
<h2>Caveats</h2>
<ul>
<li>Trades overlap in time only within a stage, and blocks differ across stages, so the pooled sample mixes configurations.</li>
<li>Splitting by many attributes and reporting the striking ones is itself a multiple-testing problem. Only the Holm-adjusted
p-values are meaningful, and even those were not pre-registered.</li>
<li>Any pattern that survives should be frozen as a filter and tested on an unspent block. None is left before the holdout,
so this needs the backfill.</li>
</ul>
"""
    return FR._page("Winning vs losing setup trades", body)


def main() -> None:
    df = store.load_m15()
    T, num = build(df)
    OUT.mkdir(parents=True, exist_ok=True)
    T.to_csv(OUT / "trades_with_features.csv", index=False)
    (OUT / "win_loss_report.html").write_text(page(T, num), encoding="utf-8")
    print("trades", len(T), "winners", int(T["win"].sum()))
    print(num.round(3).to_string())


if __name__ == "__main__":
    main()
