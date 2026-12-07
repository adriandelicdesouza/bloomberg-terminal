"""One-origin example: candles, FVG and order-block zones alive at the origin, and the projection fan vs what happened.

Visualization only. Order blocks are not part of the scored model, and the frozen config is not changed.
Origins in the holdout (test_end onward) are refused.

Usage: python -m research.fvg_mc.example --at "2026-04-15 12:00"
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from forex.fxdata import store
from forex.paths import PKG_ROOT as ROOT
from forex.research import features as F

from . import mc as M
from . import report as R
from . import signals as S

OUT_DIR = ROOT / "reports" / "fvg_mc"
PRE, POST = 120, M.H_MAX  # bars shown before and after the origin
SEARCH = 200  # zones are searched this many bars back


def alive_fvgs(hi, lo, a, o, min_atr, lookback):
    """FVGs born at or before origin o that are still unfilled and within lookback at o."""
    out = []
    for t in range(max(2, o - lookback), o + 1):
        if not np.isfinite(a[t]):
            continue
        if lo[t] > hi[t - 2] and lo[t] - hi[t - 2] >= min_atr * a[t]:
            d, bot, top = 1, hi[t - 2], lo[t]
        elif hi[t] < lo[t - 2] and lo[t - 2] - hi[t] >= min_atr * a[t]:
            d, bot, top = -1, hi[t], lo[t - 2]
        else:
            continue
        filled = any(
            (d > 0 and lo[u] <= bot) or (d < 0 and hi[u] >= top)
            for u in range(t + 1, o + 1)
        )
        if not filled and o - t <= lookback:
            out.append({"dir": d, "bot": bot, "top": top, "start": t - 2, "born": t})
    return out


def alive_obs(hi, lo, op, cl, o, n=10):
    """Order blocks (Pine logic: break of the n-bar range, last opposing candle) not yet invalidated at o."""
    seen, out = set(), []
    for t in range(max(n, o - SEARCH), o + 1):
        for sign in (1, -1):
            if sign > 0 and cl[t] > hi[t - n : t].max():
                cand = [i for i in range(1, n + 1) if cl[t - i] < op[t - i]]
                if not cand:
                    continue
                c = t - cand[0]
                top, bot = hi[c], lo[c]
                dead = any(cl[u] < bot for u in range(t + 1, o + 1))
            elif sign < 0 and cl[t] < lo[t - n : t].min():
                cand = [i for i in range(1, n + 1) if cl[t - i] > op[t - i]]
                if not cand:
                    continue
                c = t - cand[0]
                top, bot = hi[c], lo[c]
                dead = any(cl[u] > top for u in range(t + 1, o + 1))
            else:
                continue
            key = (sign, c)
            if not dead and key not in seen:
                seen.add(key)
                out.append({"dir": sign, "bot": bot, "top": top, "start": c, "born": t})
    return out


def render_chart(df_win, w0, o, zones, fan, real, p0, caption):
    W, Hp, pad = 980, 460, 42
    w1 = w0 + len(df_win) - 1
    op, hi, lo, cl = (
        df_win[c].to_numpy(float) for c in ("open", "high", "low", "close")
    )
    fp = p0 * np.exp(fan)
    rp = p0 * np.exp(real)
    vals = [lo.min(), hi.max(), fp.min(), fp.max(), rp.min(), rp.max()]
    for z in zones:
        vals += [z["bot"], z["top"]]
    vmin, vmax = min(vals), max(vals)
    span = (vmax - vmin) or 1.0

    def X(i):
        return pad + (i - w0) * (W - 2 * pad) / (w1 - w0)

    def Y(v):
        return Hp - pad - (v - vmin) * (Hp - 2 * pad) / span

    bw = max(1.0, (W - 2 * pad) / (w1 - w0 + 1) * 0.6)
    parts = [f'<svg viewBox="0 0 {W} {Hp}" width="100%" role="img">']
    for z in zones:
        x0 = X(max(z["start"], w0))
        x1 = X(w1)
        col = (
            ("#2563eb" if z["dir"] > 0 else "#dc2626")
            if z["kind"] == "fvg"
            else ("#0d9488" if z["dir"] > 0 else "#ea580c")
        )
        op_ = 0.16 if z["kind"] == "fvg" else 0.22
        parts.append(
            f'<rect x="{x0:.1f}" y="{Y(z["top"]):.1f}" width="{x1 - x0:.1f}" '
            f'height="{max(1, Y(z["bot"]) - Y(z["top"])):.1f}" fill="{col}" fill-opacity="{op_}" '
            f'stroke="{col}" stroke-opacity="0.5"/>'
        )
    for k in range(len(df_win)):
        i = w0 + k
        x = X(i)
        col = "#0a7d33" if cl[k] >= op[k] else "#b3261e"
        parts.append(
            f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{Y(hi[k]):.1f}" y2="{Y(lo[k]):.1f}" stroke="{col}"/>'
        )
        ty, by = Y(max(op[k], cl[k])), Y(min(op[k], cl[k]))
        parts.append(
            f'<rect x="{x - bw / 2:.1f}" y="{ty:.1f}" width="{bw:.1f}" height="{max(1, by - ty):.1f}" fill="{col}"/>'
        )
    fx = [(X(o + s), Y(fp[2, s - 1])) for s in range(1, M.H_MAX + 1)]
    bx = [(X(o + s), Y(fp[0, s - 1])) for s in range(1, M.H_MAX + 1)][::-1]
    parts.append(
        f'<polygon points="{R._pts(fx + bx)}" fill="#3b82f6" fill-opacity="0.18"/>'
    )
    med = [(X(o), Y(p0))] + [(X(o + s), Y(fp[1, s - 1])) for s in range(1, M.H_MAX + 1)]
    parts.append(
        f'<polyline points="{R._pts(med)}" fill="none" stroke="#3b82f6" stroke-width="1.4" stroke-dasharray="4 3"/>'
    )
    real_pts = [(X(o), Y(p0))] + [
        (X(o + s), Y(rp[s - 1])) for s in range(1, M.H_MAX + 1)
    ]
    parts.append(
        f'<polyline points="{R._pts(real_pts)}" fill="none" stroke="#e8710a" stroke-width="1.8"/>'
    )
    parts.append(
        f'<line x1="{X(o):.1f}" x2="{X(o):.1f}" y1="{pad}" y2="{Hp - pad}" stroke="#666" stroke-dasharray="2 2"/>'
    )
    parts.append(
        f'<text x="{X(o) + 4:.1f}" y="{pad - 8}" font-size="11" fill="#444">origin</text>'
    )
    for frac in np.linspace(0, 1, 5):
        v = vmin + frac * span
        parts.append(
            f'<text x="4" y="{Y(v) + 4:.1f}" font-size="10" fill="#666">{v:.5f}</text>'
        )
    parts.append("</svg>")
    return f"<figure>{''.join(parts)}<figcaption>{caption}</figcaption></figure>"


def main() -> None:
    ap = argparse.ArgumentParser(prog="fvg_mc.example")
    ap.add_argument("--at", default="2026-04-15 12:00")
    ap.add_argument("--config", default=str(ROOT / "config" / "fvg_mc_stage1.json"))
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text())
    df = store.load_m15()
    close = df["close"]
    ts = pd.Timestamp(a.at, tz="UTC")
    o = int(df.index.get_indexer([ts], method="pad")[0])
    if pd.Timestamp(cfg["test_end"], tz="UTC") <= df.index[o]:
        raise SystemExit(
            "origin is in the holdout (test_end onward); refusing to show it"
        )
    if o < PRE + 300 or o + POST >= len(df):
        raise SystemExit("origin too close to the edge of the data")

    state = S.state(
        df,
        k=cfg["swing_k"],
        atr_len=cfg["atr_len"],
        min_atr=cfg["fvg_min_atr"],
        lookback=cfg["fvg_lookback"],
    )
    hi, lo, op, cl = (df[c].to_numpy(float) for c in ("high", "low", "open", "close"))
    a14 = S.atr(df, cfg["atr_len"]).to_numpy(float)
    fvgs = alive_fvgs(hi, lo, a14, o, cfg["fvg_min_atr"], cfg["fvg_lookback"])
    obs = alive_obs(hi, lo, op, cl, o)
    zones = [dict(z, kind="fvg") for z in fvgs] + [dict(z, kind="ob") for z in obs]

    ts_test = pd.Timestamp(cfg["test_start"], tz="UTC")
    purge = pd.Timedelta(minutes=F.BAR_MIN * cfg["purge_bars"])
    train_mask = pd.Series(df.index < ts_test - purge, index=df.index)
    pools, _, fallback = M.build_pools(close, state, train_mask, cfg["min_pool"])
    s = int(state.iloc[o])
    rng = np.random.default_rng(cfg["seed"])
    cc = M.simulate(pools[s], cfg["n_paths"], M.H_MAX, rng)
    fan = np.quantile(cc, M.TAUS, axis=0)

    p0 = float(cl[o])
    lc = np.log(close.to_numpy(float))
    real = lc[o + 1 : o + M.H_MAX + 1] - lc[o]
    w0 = o - PRE
    win = df.iloc[w0 : o + POST + 1]
    caption = (
        f"EUR/USD 15m, origin {df.index[o]:%Y-%m-%d %H:%M} UTC. Blue zones: unfilled FVGs. Teal and orange: "
        f"order blocks not yet invalidated. Blue fan: 10-90% and median projection. Orange: what happened. "
        f"State {s}."
    )
    chart = render_chart(win, w0, o, zones, fan, real, p0, caption)

    rows = []
    for name, bars in F.HORIZON_BARS.items():
        q = [p0 * np.exp(fan[i, bars - 1]) for i in range(3)]
        actual = float(cl[o + bars])
        inside = "yes" if q[0] <= actual <= q[2] else "no"
        rows.append(
            f"<tr><td>{name}</td><td>{q[0]:.5f}</td><td>{q[1]:.5f}</td><td>{q[2]:.5f}</td>"
            f"<td>{actual:.5f}</td><td>{inside}</td>"
            f"<td>{(cc[:, bars - 1] > 0).mean():.1%}</td></tr>"
        )
    zrows = "".join(
        f"<tr><td>{'FVG' if z['kind'] == 'fvg' else 'Order block'}</td><td>{'bullish' if z['dir'] > 0 else 'bearish'}</td>"
        f"<td>{df.index[z['start']]:%m-%d %H:%M}</td><td>{z['bot']:.5f}</td><td>{z['top']:.5f}</td></tr>"
        for z in zones
    )
    body = f"""
<h1>One run: FVGs, order blocks and the projection</h1>
<div class="note">Visualization of one origin in the sealed block. Order blocks are not part of the scored model.
The projection is regenerated with the same method and config, so its random draws differ from the scored run.</div>
<h2>Chart</h2>
<div>{chart}</div>
<h2>Projection vs what happened</h2>
<table><tr><th>Horizon</th><th>10%</th><th>50%</th><th>90%</th><th>Actual close</th><th>Inside 80%?</th><th>P(up)</th></tr>
{"".join(rows)}</table>
<h2>Zones alive at the origin</h2>
<table><tr><th>Type</th><th>Direction</th><th>Formed (UTC)</th><th>Bottom</th><th>Top</th></tr>{zrows or "<tr><td colspan=5>none</td></tr>"}</table>
<p>State {s}. Projection pool: {len(pools[s]):,} returns{" (fallback to all returns)" if s in fallback else ""}.</p>
"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / "example_run.html"
    path.write_text(R._page("FVG and order block example", body), encoding="utf-8")
    print("report", path, "fvgs", len(fvgs), "obs", len(obs))


if __name__ == "__main__":
    main()
