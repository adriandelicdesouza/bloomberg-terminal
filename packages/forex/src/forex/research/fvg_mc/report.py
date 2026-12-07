"""Self-contained HTML reports for the FVG Monte Carlo research. Inline CSS and SVG only; no external code."""

from __future__ import annotations

import html

import numpy as np

from forex.research import features as F

CSS = """
body{font:14px/1.5 system-ui,sans-serif;margin:24px auto;padding:0 16px;color:#1d1d1f;background:#fafafa;max-width:1000px}
h1{font-size:20px;margin:0 0 4px} h2{font-size:16px;margin:28px 0 8px}
table{border-collapse:collapse;width:100%;margin:8px 0;background:#fff}
th,td{border-bottom:1px solid #e3e3e3;padding:6px 8px;text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}
.note{background:#fff7e0;border:1px solid #f0d78a;padding:10px 12px;border-radius:6px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
figure{margin:0;background:#fff;border:1px solid #e3e3e3;border-radius:6px;padding:8px}
figcaption{font-size:12px;color:#666}
.pass{color:#0a7d33}.fail{color:#b3261e}
code{font-size:12px}
@media (max-width:700px){.grid{grid-template-columns:1fr}}
"""


def _pts(pairs) -> str:
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in pairs)


def fan_svg(
    hist,
    fan,
    real,
    price0: float,
    caption: str,
    w: int = 460,
    h: int = 240,
    pad: int = 26,
) -> str:
    hist = np.asarray(hist, dtype=float)
    fan = np.asarray(fan, dtype=float)
    H = fan.shape[1]
    fp = price0 * np.exp(fan)
    rp = None if real is None else price0 * np.exp(np.asarray(real, dtype=float))
    o = len(hist) - 1
    n = o + H + 1
    vals = [hist.min(), hist.max(), fp.min(), fp.max()]
    if rp is not None:
        vals += [rp.min(), rp.max()]
    lo, hi = float(min(vals)), float(max(vals))
    span = (hi - lo) or 1.0

    def X(i):
        return pad + i * (w - 2 * pad) / (n - 1)

    def Y(v):
        return h - pad - (v - lo) * (h - 2 * pad) / span

    steps = range(1, H + 1)
    up = [(X(o + s), Y(fp[2, s - 1])) for s in steps]
    dn = [(X(o + s), Y(fp[0, s - 1])) for s in steps][::-1]
    med = [(X(o), Y(price0))] + [(X(o + s), Y(fp[1, s - 1])) for s in steps]
    past = [(X(i), Y(v)) for i, v in enumerate(hist)]
    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" role="img">',
        f'<polygon points="{_pts(up + dn)}" fill="#3b82f6" fill-opacity="0.18"/>',
        f'<polyline points="{_pts(past)}" fill="none" stroke="#1d1d1f" stroke-width="1.4"/>',
        f'<polyline points="{_pts(med)}" fill="none" stroke="#3b82f6" stroke-width="1.4" stroke-dasharray="4 3"/>',
    ]
    if rp is not None:
        real_pts = [(X(o), Y(price0))] + [(X(o + s), Y(rp[s - 1])) for s in steps]
        parts.append(
            f'<polyline points="{_pts(real_pts)}" fill="none" stroke="#e8710a" stroke-width="1.6"/>'
        )
    parts.append(
        f'<line x1="{X(o):.1f}" x2="{X(o):.1f}" y1="{pad}" y2="{h - pad}" stroke="#999" stroke-dasharray="2 2"/>'
    )
    parts.append("</svg>")
    return f"<figure>{''.join(parts)}<figcaption>{html.escape(caption)}</figcaption></figure>"


def _page(title: str, body: str) -> str:
    return (
        f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body>{body}</body></html>"
    )


METHOD = """
<ul>
<li>Signals: swing pivots of order k, confirmed k bars late so nothing is used before it is known, and the newest
unfilled three-candle fair value gap, sized against ATR.</li>
<li>State: nine joint states. Each projection bootstraps 15-minute returns that began in the same state, falling back
to all training returns when a state has fewer samples than min_pool.</li>
<li>The state is held fixed across a whole projection. In reality it changes inside the horizon, and that is ignored.</li>
<li>Training ends 96 bars before the test block. Origins are every stride-th bar, so neighbouring origins overlap and
are not independent.</li>
<li>Baselines: the unconditioned bootstrap for intervals; the training base rate and 0.5 for direction.</li>
<li>Data: the local store begins 2023-03, not 2016 as in SPEC.md, so the training history here is shorter than designed.</li>
</ul>
"""


def eval_page(cfg: dict, res: dict, samples: list, meta: dict, cfg_hash: str) -> str:
    rows = []
    for name, h in res["horizons"].items():
        d, iv = h["direction"], h["interval"]
        cls, verdict = (
            ("pass", "beats both")
            if h["beats_both_baselines"]
            else ("fail", "does not beat both")
        )
        rows.append(
            f"<tr><td>{name}</td><td>{h['n']}</td>"
            f"<td>{d['brier_model']:.4f}</td><td>{d['brier_base']:.4f}</td>"
            f"<td>{d['logloss_model']:.4f}</td><td>{d['logloss_base']:.4f}</td>"
            f"<td>{iv['coverage80_model']:.1%}</td><td>{iv['coverage80_base']:.1%}</td>"
            f"<td>{iv['pinball_model']:.5f}</td><td>{iv['pinball_base']:.5f}</td>"
            f"<td class='{cls}'>{verdict}</td></tr>"
        )
    n_beats = sum(h["beats_both_baselines"] for h in res["horizons"].values())
    svgs = "".join(
        fan_svg(
            s["hist"],
            s["fan"],
            s["real"],
            s["price"],
            f"{s['time']} UTC, state {s['state']}, "
            f"blue: 10-90% fan and median, orange: realized",
        )
        for s in samples
    )
    setup = [
        ("Stage / run", f"{cfg['name']} / run {cfg['run']}"),
        ("Config hash", cfg_hash),
        (
            "Sealed test block",
            f"{res['test'][0][:10]} to {res['test'][1][:10]} (not used for training)",
        ),
        (
            "Training rows",
            f"{meta['train_rows']:,} from {meta['train_from'][:16]} to {meta['train_to'][:16]}",
        ),
        (
            "Projection origins",
            f"{res['n_origins']} (every {meta['stride']} bars, overlapping)",
        ),
        ("Paths per origin / seed", f"{meta['n_paths']} / {meta['seed']}"),
        (
            "Swing order / FVG min ATR / lookback",
            f"{cfg['swing_k']} / {cfg['fvg_min_atr']} / {cfg['fvg_lookback']} bars",
        ),
        ("Min pool before state fallback", f"{meta['min_pool']:,} returns"),
        (
            "States that fell back to all returns",
            ", ".join(map(str, res["fallback_states"])) or "none",
        ),
    ]
    setup_rows = "".join(
        f"<tr><td>{html.escape(k)}</td><td style='text-align:left'>{html.escape(str(v))}</td></tr>"
        for k, v in setup
    )
    body = f"""
<h1>FVG and reversal Monte Carlo: sealed-block evaluation</h1>
<div class="note">Research output, not a trading signal. This block was scored once. Calibration is judged against
two baselines, and a single block is not enough to call an edge.</div>
<h2>Setup</h2>
<table>{setup_rows}</table>
<h2>Results</h2>
<table>
<tr><th>Horizon</th><th>Origins</th><th>Brier model</th><th>Brier base</th><th>LogLoss model</th><th>LogLoss base</th>
<th>80% cover model</th><th>80% cover base</th><th>Pinball model</th><th>Pinball base</th><th>Verdict</th></tr>
{"".join(rows)}
</table>
<p>Beats both baselines at {n_beats} of {len(res["horizons"])} horizons. The pre-registered bar is 14 of 20 scored runs,
so one run cannot meet it alone. Target coverage for the 80% band is 80%.</p>
<h2>Sample projections on the sealed block</h2>
<div class="grid">{svgs}</div>
<h2>Method and caveats</h2>
{METHOD}
"""
    return _page("FVG Monte Carlo: sealed-block evaluation", body)


def projection_page(cfg: dict, latest: dict, close, cfg_hash: str) -> str:
    p0 = latest["price"]
    fan = np.asarray(latest["fan"], dtype=float)
    hist = close.iloc[-288:].to_numpy(dtype=float)
    rows = []
    for name, bars in F.HORIZON_BARS.items():
        q = [p0 * np.exp(fan[i][bars - 1]) for i in range(3)]
        rows.append(
            f"<tr><td>{name}</td><td>{q[0]:.5f}</td><td>{q[1]:.5f}</td><td>{q[2]:.5f}</td>"
            f"<td>{latest['p_up'][name]:.1%}</td><td>{latest['p_up_uncond'][name]:.1%}</td></tr>"
        )
    fb = (
        " (state had too few samples, so all returns were used)"
        if latest["state_fallback"]
        else ""
    )
    body = f"""
<h1>EUR/USD forward projection (FVG and reversal Monte Carlo)</h1>
<div class="note">Not scored and not a forecast. Calibration is what the sealed-block evaluation tests.</div>
<p>As of <b>{html.escape(latest["as_of"][:16])} UTC</b>, last price <b>{p0:.5f}</b>, state <b>{latest["state"]}</b>
from {latest["pool_size"]:,} conditioned returns{fb}. Config <code>{cfg_hash}</code>.</p>
<h2>Forward fan</h2>
<div class="grid">{fan_svg(hist, fan, None, p0, "Last 288 bars, with the projected 10-90% fan and median to 1d")}</div>
<h2>Quantile prices by horizon</h2>
<table>
<tr><th>Horizon</th><th>10%</th><th>50%</th><th>90%</th><th>P(up) conditioned</th><th>P(up) unconditioned</th></tr>
{"".join(rows)}
</table>
<h2>Method and caveats</h2>
{METHOD}
"""
    return _page("EUR/USD forward projection", body)
