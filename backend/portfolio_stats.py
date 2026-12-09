"""Portfolio statistics: performance ratios, benchmark regression, tail risk, and
covariance-based risk decomposition."""

from __future__ import annotations

import math

import numpy as np

TD = 252


def perf_stats(
    values: list[float], bench: list[float] | None, rf_annual: float
) -> dict:
    v = np.asarray([x for x in values if x is not None], float)
    if len(v) < 3:
        return {"n": len(v), "note": "not enough history"}
    r = v[1:] / v[:-1] - 1
    n = len(r)
    rf_d = (1 + rf_annual) ** (1 / TD) - 1
    ex = r - rf_d
    mu, sd = r.mean(), r.std(ddof=1)
    dd = np.minimum(ex, 0)
    dsd = math.sqrt((dd**2).mean()) if n else 0.0
    peak = np.maximum.accumulate(v)
    mdd = float((v / peak - 1).min())
    total = v[-1] / v[0] - 1
    ann_ret = (1 + total) ** (TD / n) - 1 if total > -1 else -1.0
    out = {
        "n": n,
        "rf": rf_annual,
        "total_return": total,
        "ann_return": ann_ret,
        "ann_vol": sd * math.sqrt(TD),
        "sharpe": ex.mean() / sd * math.sqrt(TD) if sd else None,
        "sortino": ex.mean() / dsd * math.sqrt(TD) if dsd else None,
        "max_drawdown": mdd,
        "calmar": ann_ret / abs(mdd) if mdd else None,
        "best_day": float(r.max()),
        "worst_day": float(r.min()),
        "win_rate": float((r > 0).mean()),
        "skew": float(((r - mu) ** 3).mean() / sd**3) if sd else None,
        "kurtosis": float(((r - mu) ** 4).mean() / sd**4 - 3) if sd else None,
        "var95": float(-np.percentile(r, 5)),
        "cvar95": float(-r[r <= np.percentile(r, 5)].mean()),
        "profit_factor": float(r[r > 0].sum() / -r[r < 0].sum())
        if (r < 0).any()
        else None,
    }
    if bench is not None and len(bench) == len(values):
        bv = np.asarray(bench, float)
        ok = np.isfinite(bv)
        bv = bv[ok]
        if len(bv) == len(v):
            br = bv[1:] / bv[:-1] - 1
            bex = br - rf_d
            var_b = bex.var(ddof=1)
            beta = float(np.cov(ex, bex, ddof=1)[0, 1] / var_b) if var_b else None
            alpha_d = ex.mean() - (beta or 0) * bex.mean()
            te = (r - br).std(ddof=1)
            corr = float(np.corrcoef(r, br)[0, 1])
            up, dn = br > 0, br < 0
            out.update(
                {
                    "beta": beta,
                    "alpha_ann": float(alpha_d * TD),
                    "corr": corr,
                    "r2": corr**2,
                    "tracking_error": float(te * math.sqrt(TD)),
                    "info_ratio": float((r - br).mean() / te * math.sqrt(TD))
                    if te
                    else None,
                    "bench_return": float(bv[-1] / bv[0] - 1),
                    "up_capture": float(r[up].mean() / br[up].mean())
                    if up.any() and br[up].mean()
                    else None,
                    "down_capture": float(r[dn].mean() / br[dn].mean())
                    if dn.any() and br[dn].mean()
                    else None,
                    "treynor": float(ex.mean() * TD / beta) if beta else None,
                    "alpha_t": float(
                        alpha_d
                        / (np.std(ex - (beta or 0) * bex, ddof=2) / math.sqrt(n))
                    )
                    if n > 3
                    else None,
                }
            )
    return out


def risk_decomp(rets, weights: dict[str, float], bench_ret=None) -> dict:
    """rets: DataFrame of daily returns (columns = tickers). weights sum to 1 over held
    names."""
    cols = [c for c in weights if c in rets.columns and rets[c].notna().sum() > 30]
    if len(cols) < 2:
        return {"note": "not enough holdings history"}
    R = rets[cols].dropna(how="all").fillna(0.0)
    w = np.array([weights[c] for c in cols], float)
    w = w / w.sum()
    S = np.cov(R.values.T, ddof=1)
    S = 0.9 * S + 0.1 * np.diag(np.diag(S))  # mild shrinkage toward diagonal
    var = float(w @ S @ w)
    sig = math.sqrt(var)
    mrc = S @ w
    rc = w * mrc / var if var else np.zeros_like(w)
    vols = np.sqrt(np.diag(S))
    corr = S / np.outer(vols, vols)
    pairs = sorted(
        (
            (cols[i], cols[j], float(corr[i, j]))
            for i in range(len(cols))
            for j in range(i + 1, len(cols))
        ),
        key=lambda x: -x[2],
    )
    betas = {}
    if bench_ret is not None:
        b = bench_ret.reindex(R.index).fillna(0.0).values
        vb = b.var(ddof=1)
        for i, c in enumerate(cols):
            betas[c] = (
                float(np.cov(R.values[:, i], b, ddof=1)[0, 1] / vb) if vb else None
            )
    hhi = float((w**2).sum())
    z95 = 1.645
    return {
        "n_obs": int(len(R)),
        "port_vol": sig * math.sqrt(TD),
        "var95_1d": z95 * sig,
        "avg_corr": float(np.mean([p[2] for p in pairs])),
        "div_ratio": float((w @ vols) / sig) if sig else None,
        "eff_n": 1 / hhi,
        "eff_n_risk": float(1 / (rc**2).sum()) if (rc**2).sum() else None,
        "hhi": hhi,
        "port_beta": float(sum(w[i] * (betas.get(c) or 0) for i, c in enumerate(cols)))
        if betas
        else None,
        "rows": sorted(
            [
                {
                    "ticker": c,
                    "weight": float(w[i]),
                    "vol": float(vols[i] * math.sqrt(TD)),
                    "risk_contrib": float(rc[i]),
                    "beta": betas.get(c),
                }
                for i, c in enumerate(cols)
            ],
            key=lambda x: -x["risk_contrib"],
        ),
        "top_pairs": [{"a": a, "b": b_, "corr": c} for a, b_, c in pairs[:6]],
        "low_pairs": [{"a": a, "b": b_, "corr": c} for a, b_, c in pairs[-3:]],
    }
