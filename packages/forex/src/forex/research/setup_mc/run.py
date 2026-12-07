"""setup_mc CLI: freeze | score | status

freeze  record the config in the ledger (required before scoring)
score   run the setup engine over the sealed block once, Monte Carlo the trades, record, write the report
status  show any open position and recent setups as of the newest bar (not scored)
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from forex.fxdata import store
from forex.paths import PKG_ROOT as ROOT
from forex.research import ledger as L
from forex.research.fvg_mc import report as FR

from . import engine as E
from . import mc as M

OUT = ROOT / "reports" / "setup_mc"
DEFAULT_CFG = ROOT / "config" / "setup_mc_stage1.json"


def window(df: pd.DataFrame, cfg: dict):
    ts = pd.Timestamp(cfg["test_start"], tz="UTC")
    te = pd.Timestamp(cfg["test_end"], tz="UTC")
    w0 = ts - pd.Timedelta(days=cfg["warmup_days"])
    return (
        df[(df.index >= w0) & (df.index < te)],
        ts,
        te,
    )  # never feed holdout bars to the engine


def check_coverage(df: pd.DataFrame, cfg: dict) -> None:
    end = (pd.Timestamp(cfg["test_end"]) - pd.Timedelta(days=1)).strftime("%Y-%m")
    months = pd.period_range(cfg["test_start"][:7], end, freq="M")
    have = set(df.index.tz_convert("UTC").tz_localize(None).to_period("M"))
    missing = [str(m) for m in months if m not in have]
    if missing:
        raise SystemExit(f"data incomplete for test block; missing months: {missing}")


def eval_page(cfg, res, trades, idx, totals, cfg_hash) -> str:
    s, b, lk = res["summary"], res["bootstrap"], res["luck"]
    rows = "".join(
        f"<tr><td>{t['t_in'][:16]}</td><td>{'long' if t['dir'] > 0 else 'short'}</td><td>{t['t_out'][:16]}</td>"
        f"<td>{t['reason']}</td><td>{t['ret'] * 1e4:+.1f}</td></tr>"
        for t in trades
    )
    eq = np.cumsum([t["ret"] for t in trades]) * 1e4
    eq_svg = _line_svg(eq, "cumulative return per trade, bp")
    hist_svg = _hist_svg(
        totals * 1e4, res["summary"]["total"] * 1e4, "bootstrap total return, bp"
    )
    body = f"""
<h1>Setup Monte Carlo: sealed-block evaluation</h1>
<div class="note">Research output, not a trading signal. One sealed block, scored once. The rules have no fitted
parameters, but they were chosen by me from the earlier FVG and order-block work, so this is still a single test.</div>
<p>Stage <b>{html.escape(cfg["name"])}</b>, run {cfg["run"]}, config <code>{cfg_hash}</code>. Test block
{res["test"][0][:10]} to {res["test"][1][:10]}. Entries are one position at a time; the engine also counted
{res["skipped_in_position"]} setups that arrived while in a trade.</p>
<h2>Rules</h2>
<ul>
<li>Long: an unfilled bullish FVG, and a bullish order block that forms after it and overlaps the gap. Enter at that close.</li>
<li>Short: the mirror image.</li>
{"<li>Filter: only FVGs formed on a close beyond the previous FX day high (long) or low (short).</li>" if cfg.get("prev_day_breakout") else ""}
<li>Exit: opposite break of structure (close beyond the prior {cfg.get("exit_bos_lookback", cfg["bos_lookback"])} bars), a close through the order block,
or {cfg["max_hold_bars"]} bars, whichever comes first. Cost {cfg["cost_bps"]} bp per trade.</li>
</ul>
<h2>Trades</h2>
<table>
<tr><th>Trades</th><th>Hit rate</th><th>Mean (bp)</th><th>Total (bp)</th><th>Max drawdown (bp)</th></tr>
<tr><td>{s["n"]}</td><td>{s["hit"]:.1%}</td><td>{s["mean"] * 1e4:+.2f}</td><td>{s["total"] * 1e4:+.1f}</td><td>{s["max_dd"] * 1e4:.1f}</td></tr>
</table>
<p>Exit reasons: {html.escape(", ".join(f"{k} {v}" for k, v in res["reasons"].items()) or "none")}.</p>
<div class="grid">{eq_svg}{hist_svg}</div>
<h2>Luck and variance</h2>
<table>
<tr><th>Test</th><th>Result</th></tr>
<tr><td>Bootstrap total return, 5 / 50 / 95 %</td><td>{b["total_q"][0] * 1e4:+.1f} / {b["total_q"][1] * 1e4:+.1f} / {b["total_q"][2] * 1e4:+.1f} bp</td></tr>
<tr><td>Bootstrap max drawdown, 5 / 50 / 95 %</td><td>{b["max_dd_q"][0] * 1e4:.1f} / {b["max_dd_q"][1] * 1e4:.1f} / {b["max_dd_q"][2] * 1e4:.1f} bp</td></tr>
<tr><td>Share of bootstrap runs with positive total</td><td>{b["p_total_positive"]:.1%}</td></tr>
<tr><td>Random-entry null, mean trade (5 / 50 / 95 %)</td><td>{lk["null_mean_q"][0] * 1e4:+.2f} / {lk["null_mean_q"][1] * 1e4:+.2f} / {lk["null_mean_q"][2] * 1e4:+.2f} bp</td></tr>
<tr><td>Actual mean trade</td><td>{lk["actual_mean"] * 1e4:+.2f} bp</td></tr>
<tr><td>P(random placement does at least as well)</td><td>{lk["p_actual_at_least_null"]:.3f}</td></tr>
</table>
<p>A small p-value means random entries rarely match the setups. A large one means the setups are no better than luck.
The null keeps the trade count, holding periods and long/short split, so it does not test drift on its own.</p>
<h2>All trades</h2>
<table><tr><th>Entry (UTC)</th><th>Side</th><th>Exit (UTC)</th><th>Reason</th><th>Return (bp)</th></tr>{rows}</table>
<h2>Caveats</h2>
<ul>
<li>One block of about six months. The 14-of-20 bar from SPEC.md is for a full walk-forward, so this cannot pass or fail it.</li>
<li>Overlapping order blocks can trigger the same FVG more than once; setups are counted per FVG and block pair.</li>
<li>Costs are a flat {cfg["cost_bps"]} bp round trip. Slippage and swap are not modelled.</li>
<li>The 2026-08 holdout was not read.</li>
</ul>
"""
    return FR._page("Setup Monte Carlo: sealed-block evaluation", body)


def _line_svg(vals, caption, w=460, h=200, pad=26) -> str:
    if len(vals) == 0:
        return "<figure><figcaption>no trades</figcaption></figure>"
    vals = np.asarray(vals, float)
    lo, hi = min(0.0, vals.min()), max(0.0, vals.max())
    span = (hi - lo) or 1.0
    n = len(vals)

    def X(i):
        return pad + i * (w - 2 * pad) / max(1, n - 1)

    def Y(v):
        return h - pad - (v - lo) * (h - 2 * pad) / span

    pts = [(X(i), Y(v)) for i, v in enumerate(vals)]
    svg = (
        f'<svg viewBox="0 0 {w} {h}" width="100%"><line x1="{pad}" x2="{w - pad}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" '
        f'stroke="#999" stroke-dasharray="2 2"/><polyline points="{FR._pts(pts)}" fill="none" stroke="#1d1d1f" '
        f'stroke-width="1.5"/></svg>'
    )
    return f"<figure>{svg}<figcaption>{html.escape(caption)}</figcaption></figure>"


def _hist_svg(vals, actual, caption, w=460, h=200, pad=26, bins=40) -> str:
    counts, edges = np.histogram(vals, bins=bins)
    top = counts.max() or 1
    bw = (w - 2 * pad) / bins
    bars = []
    for i, c in enumerate(counts):
        bh = (h - 2 * pad) * c / top
        x = pad + i * bw
        bars.append(
            f'<rect x="{x:.1f}" y="{h - pad - bh:.1f}" width="{bw - 1:.1f}" height="{bh:.1f}" fill="#3b82f6" fill-opacity="0.5"/>'
        )
    xa = pad + (actual - edges[0]) / (edges[-1] - edges[0] or 1) * (w - 2 * pad)
    bars.append(
        f'<line x1="{xa:.1f}" x2="{xa:.1f}" y1="{pad}" y2="{h - pad}" stroke="#e8710a" stroke-width="2"/>'
    )
    svg = f'<svg viewBox="0 0 {w} {h}" width="100%">{"".join(bars)}</svg>'
    return f"<figure>{svg}<figcaption>{html.escape(caption)} (orange: actual)</figcaption></figure>"


def data_fingerprint(dfv: pd.DataFrame) -> str:
    """Hash of the exact bars fed to the engine, so a score can be tied to its data."""
    return hashlib.sha256(
        pd.util.hash_pandas_object(dfv, index=True).values.tobytes()
    ).hexdigest()[:16]


def score(cfg: dict, df: pd.DataFrame, cfg_hash: str) -> None:
    if any(r["run"] == cfg["run"] for r in L.scores(cfg["name"])):
        print(
            "run",
            cfg["run"],
            "already scored; block is spent. Report:",
            OUT / "eval_report.html",
        )
        return
    L.assert_can_score(cfg, cfg["run"])
    dfv, ts, te = window(df, cfg)
    check_coverage(df, cfg)
    eng = E.run(dfv, cfg)
    idx = dfv.index
    trades = [t for t in eng["trades"] if idx[t["t_in"]] >= ts]
    rets = np.array([t["ret"] for t in trades])
    if len(rets) == 0:
        raise SystemExit("no trades in the test block; nothing to score")
    cost = cfg["cost_bps"] / 1e4
    lc = np.log(dfv.close.to_numpy(float))
    rng = np.random.default_rng(cfg["seed"])
    boot, totals = M.bootstrap(rets, cfg["boot_sims"], rng)
    ppos = np.where((idx >= ts) & (idx < te))[0]
    eligible = ppos[ppos + cfg["max_hold_bars"] < len(dfv)]
    holds = [t["t_out"] - t["t_in"] for t in trades]
    dirs = [t["dir"] for t in trades]
    luck = M.luck_null(rets, dirs, holds, lc, eligible, cost, cfg["null_sims"], rng)
    trig_in_test = [g for g in eng["trig_log"] if idx[g["t"]] >= ts]
    res = {
        "run": cfg["run"],
        "test": [str(ts), str(te)],
        "triggers_in_test": len(trig_in_test),
        "skipped_in_position": eng["skipped_in_position"],
        "summary": M.summary(rets),
        "reasons": dict(Counter(t["reason"] for t in trades)),
        "bootstrap": boot,
        "luck": luck,
        "trades": [
            {
                "dir": t["dir"],
                "t_in": str(idx[t["t_in"]]),
                "t_out": str(idx[t["t_out"]]),
                "ret": t["ret"],
                "reason": t["reason"],
            }
            for t in trades
        ],
    }
    L.record_score(cfg, res, data_hash=data_fingerprint(dfv))
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "eval_report.html"
    path.write_text(
        eval_page(cfg, res, res["trades"], idx, totals, cfg_hash), encoding="utf-8"
    )
    print(
        "scored run",
        cfg["run"],
        "trades",
        len(rets),
        "mean bp",
        round(res["summary"]["mean"] * 1e4, 2),
        "p(luck)",
        round(luck["p_actual_at_least_null"], 3),
        "report",
        path,
    )


def status(cfg: dict, df: pd.DataFrame) -> None:
    last = df.index[-1]
    recent = df[df.index >= last - pd.Timedelta(days=cfg["warmup_days"] + 10)]
    eng = E.run(recent, cfg)
    idx = recent.index
    pos = eng["open"]
    if pos:
        print(
            f"OPEN {'long' if pos['dir'] > 0 else 'short'} since {idx[pos['t_in']]} (edge {pos['edge']:.5f})"
        )
    else:
        print("no open position")
    recent_sig = [g for g in eng["trig_log"] if g["t"] >= len(recent) - 96]
    print("setups in the last 96 bars:", len(recent_sig))
    scored = L.scores(cfg["name"])
    if scored:
        rets = np.array([t["ret"] for t in scored[-1]["result"]["trades"]])
        print(
            "scored trades:",
            len(rets),
            "mean bp",
            round(float(rets.mean()) * 1e4, 2) if len(rets) else "n/a",
        )


def main() -> None:
    ap = argparse.ArgumentParser(prog="setup_mc")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("freeze", "score", "status"):
        c = sp.add_parser(name)
        c.add_argument("--config", default=str(DEFAULT_CFG))
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text())
    if a.cmd == "freeze":
        print("frozen", L.freeze(cfg))
        return
    df = store.load_m15()
    if df.empty:
        raise SystemExit("no 15m data in data/m15")
    if a.cmd == "score":
        score(cfg, df, L.config_hash(cfg))
    else:
        status(cfg, df)


if __name__ == "__main__":
    main()
