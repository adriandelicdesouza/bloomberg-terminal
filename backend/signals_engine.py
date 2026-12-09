"""Confluence signal engine: regression-based relative value, price statistics, DCF
z-scores, and a weighted confluence score.

Convention: every signal z is signed so that POSITIVE means "looks cheap / bullish" and
NEGATIVE means "looks rich / bearish".
"""

from __future__ import annotations

import math

import numpy as np

FAMILIES = ["valuation", "relative", "momentum", "analyst", "reversion"]
DEFAULT_WEIGHTS = {
    "valuation": 0.30,
    "relative": 0.25,
    "momentum": 0.20,
    "analyst": 0.10,
    "reversion": 0.15,
}
CLIP = 3.0


def winsor(x, lo=5, hi=95):
    x = np.asarray(x, float)
    a, b = np.nanpercentile(x, [lo, hi])
    return np.clip(x, a, b)


def zscore(x):
    x = np.asarray(x, float)
    m, s = np.nanmean(x), np.nanstd(x)
    return (x - m) / s if s > 1e-12 else np.zeros_like(x)


def ols_loo(X: np.ndarray, y: np.ndarray, ridge: float = 1e-3) -> dict:
    """OLS with intercept. Returns fit, leave-one-out studentised residuals (no
    in-sample flattery), R2, coefficients."""
    n, k = X.shape
    A = np.column_stack([np.ones(n), X])
    P = np.eye(k + 1) * ridge
    P[0, 0] = 0
    inv = np.linalg.inv(A.T @ A + P)
    beta = inv @ A.T @ y
    fit = A @ beta
    res = y - fit
    h = np.einsum("ij,jk,ik->i", A, inv, A)
    loo = res / np.maximum(1 - h, 1e-6)
    sd = float(np.std(loo, ddof=1))
    ss_res, ss_tot = float((res**2).sum()), float(((y - y.mean()) ** 2).sum())
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
    adj = 1 - (1 - r2) * (n - 1) / max(n - k - 1, 1)
    se = np.sqrt(np.maximum(np.diag(inv) * ss_res / max(n - k - 1, 1), 0))
    return {
        "beta": beta,
        "fit": fit,
        "loo": loo,
        "loo_sd": sd,
        "r2": r2,
        "adj_r2": adj,
        "n": n,
        "t": (beta / np.where(se > 0, se, np.nan)).tolist(),
    }


def relative_value(rows: list[dict]) -> dict:
    """Cross-sectional regressions of log multiples on fundamentals. rows need: ticker,
    ps, pe, growth, margin, roe, beta."""
    out: dict[str, dict] = {}
    diag = {}
    specs = [
        (
            "ps",
            "P/S ~ growth, margin, ROE, beta",
            ["growth", "margin", "roe", "beta"],
            lambda r: r.get("ps"),
        ),
        (
            "pe",
            "P/E ~ growth, ROE, beta",
            ["growth", "roe", "beta"],
            lambda r: r.get("pe") if (r.get("pe") or 0) > 3 else None,
        ),
    ]
    for key, label, feats, get in specs:
        ok = [
            r
            for r in rows
            if get(r)
            and get(r) > 0
            and all(r.get(f) is not None and math.isfinite(r[f]) for f in feats)
        ]
        if len(ok) < 15:
            diag[key] = {"label": label, "n": len(ok), "valid": False}
            continue
        y = np.log([get(r) for r in ok])
        X = np.column_stack([winsor([r[f] for r in ok]) for f in feats])
        Xs = np.column_stack([zscore(X[:, j]) for j in range(X.shape[1])])
        m = ols_loo(Xs, y)
        valid = m["adj_r2"] > 0.12
        diag[key] = {
            "label": label,
            "n": m["n"],
            "r2": m["r2"],
            "adj_r2": m["adj_r2"],
            "valid": bool(valid),
            "resid_sd": m["loo_sd"],
            "coef": dict(
                zip(["const"] + feats, [float(b) for b in m["beta"]], strict=False)
            ),
            "t": dict(
                zip(
                    ["const"] + feats,
                    [None if t != t else float(t) for t in m["t"]],
                    strict=False,
                )
            ),
        }
        for r, e in zip(ok, m["loo"], strict=False):
            z = (
                float(np.clip(-e / m["loo_sd"], -CLIP, CLIP))
                if m["loo_sd"] > 0
                else 0.0
            )
            out.setdefault(r["ticker"], {})[key] = {
                "z": z,
                "gap": float(-e),
                "valid": bool(valid),
            }
    return {"by_ticker": out, "diag": diag}


def price_signals(close: np.ndarray, bench: np.ndarray | None) -> dict:
    """close: daily closes, oldest first (>= ~260 obs for full signals)."""
    c = np.asarray(close, float)
    c = c[np.isfinite(c)]
    out: dict = {}
    n = len(c)
    if n < 130:
        return out
    lp = np.log(c)
    if n >= 253:
        out["mom_12_1"] = float(c[-22] / c[-253] - 1)
    t = np.arange(126)
    y = lp[-126:]
    A = np.column_stack([np.ones(126), t])
    beta, *_ = np.linalg.lstsq(A, y, rcond=None)
    res = y - A @ beta
    s2 = (res**2).sum() / 124
    se = math.sqrt(s2 / ((t - t.mean()) ** 2).sum())
    out["trend_t"] = float(beta[1] / se) if se > 0 else 0.0
    out["trend_ann"] = float(beta[1] * 252)
    win = min(200, n)
    ma = np.convolve(lp, np.ones(win) / win, mode="valid")
    dev = lp[win - 1 :] - ma
    out["dev_z"] = float((dev[-1] - dev.mean()) / dev.std()) if dev.std() > 0 else 0.0
    d = np.diff(lp[-120:])
    out["rv_ann"] = float(d.std(ddof=1) * math.sqrt(252))
    if bench is not None:
        b = np.asarray(bench, float)
        m = min(len(b), n, 253)
        r = np.diff(np.log(c[-m:]))
        rb = np.diff(np.log(b[-m:]))
        mask = np.isfinite(r) & np.isfinite(rb)
        r, rb = r[mask], rb[mask]
        if len(r) > 60 and rb.var() > 0:
            beta_m = float(np.cov(r, rb, ddof=1)[0, 1] / rb.var(ddof=1))
            alpha = r - beta_m * rb
            se_a = alpha.std(ddof=1) / math.sqrt(len(alpha))
            out["alpha_t"] = float(alpha.mean() / se_a) if se_a > 0 else 0.0
            out["beta_mkt"] = beta_m
    return out


def clipz(x):
    return float(np.clip(x, -CLIP, CLIP))


def families_for(sig: dict, xs: dict) -> dict:
    """Build family z-scores for one ticker. xs holds cross-sectional z of momentum etc.
    computed over the universe."""
    f: dict = {}
    v = sig.get("valuation")
    if v is not None:
        f["valuation"] = {"z": clipz(v["z"]), "detail": v}
    rel = sig.get("relative") or {}
    zs = [x["z"] for x in rel.values() if x.get("valid")]
    if zs:
        f["relative"] = {
            "z": clipz(float(np.mean(zs))),
            "detail": {k: round(x["gap"], 3) for k, x in rel.items() if x.get("valid")},
        }
    parts = [
        p
        for p in (
            xs.get("mom"),
            None if sig.get("trend_t") is None else clipz(sig["trend_t"] / 2),
            None if sig.get("alpha_t") is None else clipz(sig["alpha_t"]),
        )
        if p is not None
    ]
    if parts:
        f["momentum"] = {
            "z": clipz(float(np.mean(parts))),
            "detail": {
                "mom_12_1": sig.get("mom_12_1"),
                "trend_t": sig.get("trend_t"),
                "alpha_t": sig.get("alpha_t"),
            },
        }
    if xs.get("analyst") is not None:
        f["analyst"] = {
            "z": clipz(xs["analyst"]),
            "detail": {"upside": sig.get("street_upside"), "rec": sig.get("rec")},
        }
    if sig.get("dev_z") is not None:
        z = -sig["dev_z"]
        gate = (
            1.0 if abs(z) > 1.0 else 0.35
        )  # only treat stretched deviations as a signal
        f["reversion"] = {"z": clipz(z * gate), "detail": {"dev_z": sig["dev_z"]}}
    return f


def confluence(fams: dict, weights: dict, thr: float = 0.5, min_agree: int = 3) -> dict:
    """Weighted confluence of family z-scores and the verdict.

    Calibration status (#21): the weights, `thr`, `min_agree`, the z clip and the
    mispricing rule
    are hand-set screening choices. No backtest in this repository validates them.
    """
    ws = {k: weights.get(k, 0) for k in fams}
    tot = sum(ws.values())
    if not fams or tot <= 0:
        return {
            "score": None,
            "agree": 0,
            "n": len(fams),
            "verdict": "NO DATA",
            "mispricing": None,
            "conviction": 0.0,
        }
    score = sum(ws[k] * fams[k]["z"] for k in fams) / tot
    sgn = 1 if score > 0 else -1
    agree = sum(1 for k in fams if fams[k]["z"] * sgn > thr)
    verdict = "NEUTRAL"
    if abs(score) >= thr and agree >= min_agree:
        verdict = "LONG CANDIDATE" if score > 0 else "AVOID / TRIM"
    elif abs(score) >= thr:
        verdict = "LEAN LONG" if score > 0 else "LEAN SHORT"
    val, rel, mom = (
        fams.get(k, {}).get("z") for k in ("valuation", "relative", "momentum")
    )
    mis = None
    if (
        val is not None
        and rel is not None
        and val * rel > 0
        and min(abs(val), abs(rel)) >= 1.0
        and (mom is None or mom * val > -1.0)
    ):
        mis = "UNDERVALUED" if val > 0 else "OVERVALUED"
    return {
        "score": float(score),
        "agree": agree,
        "n": len(fams),
        "verdict": verdict,
        "mispricing": mis,
        "conviction": float(score * agree / len(fams)),
    }


# hand-set widening of the DCF belief sd; not validated by a backtest here (#21)
DEFAULT_WIDEN = 2.5
DEFAULT_THR = 0.5
DEFAULT_MIN_AGREE = 3


def valuation_z(
    dcf: dict | None,
    widen: float = DEFAULT_WIDEN,
    center: bool = False,
    dcf_bias: float | None = None,
) -> float | None:
    """DCF family z: (belief mean - price) / (sd x widen), clipped, then scaled by data
    confidence.

    `center` compares with price x exp(median log gap) instead of price, removing the
    model's
    market-wide bias. Excluded names (banks, loss-makers) get None.
    """
    if not dcf or not dcf.get("sd") or dcf.get("excluded"):
        return None
    ref = (
        dcf["price"] * math.exp(dcf_bias)
        if center and dcf_bias is not None
        else dcf["price"]
    )
    return clipz((dcf["mean"] - ref) / (dcf["sd"] * widen)) * float(
        dcf.get("conf", 1.0)
    )


def score_row(
    row: dict,
    weights: dict | None = None,
    widen: float = DEFAULT_WIDEN,
    thr: float = DEFAULT_THR,
    min_agree: int = DEFAULT_MIN_AGREE,
    center: bool = False,
    dcf_bias: float | None = None,
) -> dict:
    """Score one signals row. The only implementation: the job and /api/signals/rescore
    both use it (#12)."""
    fam = {
        k: float(v)
        for k, v in (row.get("families") or {}).items()
        if k != "valuation" and v is not None
    }
    vz = valuation_z(row.get("dcf"), widen, center, dcf_bias)
    if vz is not None:
        fam["valuation"] = vz
    c = confluence(
        {k: {"z": z} for k, z in fam.items()},
        weights or DEFAULT_WEIGHTS,
        thr,
        min_agree,
    )
    return {
        **row,
        "fam": fam,
        "score": c["score"],
        "agree": c["agree"],
        "n": c["n"],
        "verdict": c["verdict"],
        "mispricing": c["mispricing"],
        "mis": c["mispricing"],
        "conviction": c["conviction"],
    }


def summarize_rows(rows: list[dict]) -> dict:
    """Headline counts and the market-weighted portfolio confluence (sum of weight x
    score)."""
    held = [r for r in rows if r.get("weight")]
    return {
        "long_candidates": sum(1 for r in rows if r.get("verdict") == "LONG CANDIDATE"),
        "avoid": sum(1 for r in rows if r.get("verdict") == "AVOID / TRIM"),
        "mispricings": sum(1 for r in rows if r.get("mispricing")),
        "portfolio_confluence": sum(r["weight"] * (r.get("score") or 0.0) for r in held)
        if held
        else None,
        "held_scored": len(held),
        "names": len(rows),
    }
