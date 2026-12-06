"""Volatility surface diagnostic.

Pure functions: takes option quote rows and returns a JSON-serialisable dict.
Checks: quote hygiene, BSM implied vol per quote, OTM surface points, put-call parity,
butterfly (strike convexity) and calendar (total variance non-decreasing in expiry).
No I/O here; the web layer fetches the chain.
"""

from __future__ import annotations

import datetime as dt
import math

SCHEMA = "vol_surface_diagnostic/1.0"
DAYS_PER_YEAR = 365.0
MAX_LISTED = 50

DEFAULT_CFG = {
    "max_rel_spread": 0.5,
    "min_points": 5,
    "parity_tol": 0.05,
    "butterfly_tol": 1e-6,
    "calendar_tol": 1e-6,
    "k_min": -0.3,
    "k_max": 0.3,
    "k_step": 0.05,
}


def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bsm_price(
    S: float, K: float, T: float, r: float, q: float, sigma: float, is_call: bool
) -> float:
    sqrt_t = math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    df_q = math.exp(-q * T)
    df_r = math.exp(-r * T)
    if is_call:
        return S * df_q * _ncdf(d1) - K * df_r * _ncdf(d2)
    return K * df_r * _ncdf(-d2) - S * df_q * _ncdf(-d1)


def no_arb_bounds(
    S: float, K: float, T: float, r: float, q: float, is_call: bool
) -> tuple[float, float]:
    df_q = math.exp(-q * T)
    df_r = math.exp(-r * T)
    if is_call:
        return max(0.0, S * df_q - K * df_r), S * df_q
    return max(0.0, K * df_r - S * df_q), K * df_r


def implied_vol(price, S, K, T, r, q, is_call, price_tol=1e-10, max_iter=200):
    """Bisection on sigma. Returns (sigma or None, iterations, status)."""
    lo_p, hi_p = no_arb_bounds(S, K, T, r, q, is_call)
    if price <= lo_p + 1e-12:
        return None, 0, "below_intrinsic"
    if price >= hi_p - 1e-12:
        return None, 0, "above_upper_bound"
    lo, hi = 1e-6, 5.0
    if bsm_price(S, K, T, r, q, hi, is_call) < price:
        return None, 0, "above_vol_cap"
    for i in range(1, max_iter + 1):
        mid = 0.5 * (lo + hi)
        p = bsm_price(S, K, T, r, q, mid, is_call)
        if abs(p - price) < price_tol:
            return mid, i, "ok"
        if p < price:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi), max_iter, "max_iter"


def interp_iv(points: list[tuple[float, float]], x: float) -> float | None:
    """Linear interpolation over sorted (k, iv) points. No extrapolation."""
    if len(points) < 2 or x < points[0][0] or x > points[-1][0]:
        return None
    for (k0, v0), (k1, v1) in zip(points, points[1:], strict=False):
        if k0 <= x <= k1:
            if k1 == k0:
                return v0
            return v0 + (x - k0) / (k1 - k0) * (v1 - v0)
    return None


def quote_record(row: dict, S: float, r: float, q: float, as_of: dt.date, cfg: dict):
    days = (row["expiry"] - as_of).days
    K = row["strike"]
    if days <= 0:
        return None, "expired"
    if K <= 0:
        return None, "bad_strike"
    T = days / DAYS_PER_YEAR
    is_call = row["type"] == "call"
    bid, ask, last = row["bid"], row["ask"], row["last"]
    flags: list[str] = []

    if bid > 0 and ask > 0 and ask >= bid:
        mid, src = 0.5 * (bid + ask), "mid"
        spread_rel = (ask - bid) / mid
        if spread_rel > cfg["max_rel_spread"]:
            flags.append("wide_spread")
    else:
        spread_rel = None
        if bid > 0 and ask > 0:
            flags.append("crossed_market")
        elif bid > 0 or ask > 0:
            flags.append("one_sided")
        if last > 0:
            mid, src = last, "last"
            flags.append("mid_from_last")
        else:
            mid, src = 0.0, "none"
            flags.append("no_price")

    F = S * math.exp((r - q) * T)
    k = math.log(K / F)
    otm_side = "call" if K >= F else "put"
    is_otm = row["type"] == otm_side

    iv, iters, iv_status = None, 0, "no_price"
    if mid > 0:
        iv, iters, iv_status = implied_vol(mid, S, K, T, r, q, is_call)
        if iv_status != "ok":
            flags.append("iv_" + iv_status)

    used = is_otm and iv is not None and not flags
    call_equiv = None
    if used:
        df_q, df_r = math.exp(-q * T), math.exp(-r * T)
        call_equiv = mid if is_call else mid + S * df_q - K * df_r

    rec = {
        "expiry": row["expiry"].isoformat(),
        "T": T,
        "forward": F,
        "strike": K,
        "type": row["type"],
        "log_moneyness": k,
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "mid_source": src,
        "spread_rel": spread_rel,
        "is_otm": is_otm,
        "iv": iv,
        "iv_status": iv_status,
        "iv_iterations": iters,
        "used_in_surface": used,
        "flags": flags,
        "_call_equiv": call_equiv,  # internal, stripped before return
    }
    return rec, None


def check_parity(quotes: list[dict], S: float, r: float, q: float, tol: float) -> dict:
    pairs: dict = {}
    for rec in quotes:
        if rec["mid_source"] == "mid" and rec["mid"] > 0:
            pairs.setdefault((rec["expiry"], rec["strike"]), {})[rec["type"]] = rec
    residuals, violations = [], []
    for (exp, K), sides in pairs.items():
        if "call" not in sides or "put" not in sides:
            continue
        c, p = sides["call"], sides["put"]
        expected = S * math.exp(-q * c["T"]) - K * math.exp(-r * c["T"])
        resid = (c["mid"] - p["mid"]) - expected
        residuals.append(abs(resid))
        if abs(resid) > tol:
            violations.append({"expiry": exp, "strike": K, "residual": resid})
    return {
        "tolerance": tol,
        "pairs_checked": len(residuals),
        "max_abs_residual": max(residuals) if residuals else None,
        "violation_count": len(violations),
        "violations": violations[:MAX_LISTED],
    }


def check_butterfly(call_eq_sorted: list[tuple[float, float]], tol: float) -> list[dict]:
    viol = []
    for (k0, c0), (k1, c1), (k2, c2) in zip(
        call_eq_sorted, call_eq_sorted[1:], call_eq_sorted[2:], strict=False
    ):
        s_left = (c1 - c0) / (k1 - k0)
        s_right = (c2 - c1) / (k2 - k1)
        if s_left > s_right + tol:
            viol.append({"strikes": [k0, k1, k2], "slopes": [s_left, s_right]})
    return viol


def check_calendar(
    expiries_sorted: list[dict], k_grid: list[float], grid_iv: dict, tol: float
) -> list[dict]:
    viol = []
    for j, k in enumerate(k_grid):
        prev = None
        for e in expiries_sorted:
            v = grid_iv[e["expiry"]][j]
            if v is None:
                continue
            w = v * v * e["T"]
            if prev is not None and w < prev[1] - tol:
                viol.append(
                    {
                        "log_moneyness": k,
                        "expiry_pair": [prev[0], e["expiry"]],
                        "total_variance": [prev[1], w],
                    }
                )
            prev = (e["expiry"], w)
    return viol


def _build_surface(
    rows: list[dict], S: float, r: float, q: float, as_of: dt.date, cfg: dict | None = None
) -> dict:
    """rows: dicts with expiry (date), strike, type ('call'|'put'), bid, ask, last.

    Floats; 0 means missing."""
    cfg = {**DEFAULT_CFG, **(cfg or {})}
    dropped = {"expired": 0, "bad_strike": 0}
    quotes = []
    for row in rows:
        rec, drop = quote_record(row, S, r, q, as_of, cfg)
        if drop:
            dropped[drop] += 1
        else:
            quotes.append(rec)

    by_exp: dict[str, dict] = {}
    for rec in quotes:
        e = by_exp.setdefault(
            rec["expiry"],
            {"expiry": rec["expiry"], "T": rec["T"], "forward": rec["forward"], "quotes": []},
        )
        e["quotes"].append(rec)
    expiries = sorted(by_exp.values(), key=lambda e: e["T"])

    n_grid = int(round((cfg["k_max"] - cfg["k_min"]) / cfg["k_step"])) + 1
    k_grid = [round(cfg["k_min"] + i * cfg["k_step"], 10) for i in range(n_grid)]
    grid_iv: dict[str, list] = {}
    exp_summaries = []
    butterfly_by_exp: dict[str, list] = {}
    for e in expiries:
        used = sorted(
            (x for x in e["quotes"] if x["used_in_surface"]), key=lambda x: x["log_moneyness"]
        )
        pts = [(x["log_moneyness"], x["iv"]) for x in used]
        grid_iv[e["expiry"]] = [interp_iv(pts, k) for k in k_grid]
        atm = interp_iv(pts, 0.0)
        lo = interp_iv(pts, -0.1)
        hi = interp_iv(pts, 0.1)
        flags = ["too_few_points"] if len(used) < cfg["min_points"] else []
        exp_summaries.append(
            {
                "expiry": e["expiry"],
                "T": e["T"],
                "forward": e["forward"],
                "n_quotes": len(e["quotes"]),
                "n_used": len(used),
                "atm_iv": atm,
                "skew_minus10_minus_plus10": (lo - hi)
                if (lo is not None and hi is not None)
                else None,
                "min_iv": min((p[1] for p in pts), default=None),
                "max_iv": max((p[1] for p in pts), default=None),
                "flags": flags,
            }
        )
        call_eq = sorted({(x["strike"], x["_call_equiv"]) for x in used})
        butterfly_by_exp[e["expiry"]] = check_butterfly(call_eq, cfg["butterfly_tol"])

    parity = check_parity(quotes, S, r, q, cfg["parity_tol"])
    calendar_viol = check_calendar(expiries, k_grid, grid_iv, cfg["calendar_tol"])
    butterfly_list = [{"expiry": exp, **v} for exp, vs in butterfly_by_exp.items() for v in vs]

    for x in quotes:
        x.pop("_call_equiv", None)

    status_counts: dict[str, int] = {}
    flag_counts: dict[str, int] = {}
    for x in quotes:
        status_counts[x["iv_status"]] = status_counts.get(x["iv_status"], 0) + 1
        for f in x["flags"]:
            flag_counts[f] = flag_counts.get(f, 0) + 1

    clean = (
        parity["violation_count"] == 0
        and not butterfly_list
        and not calendar_viol
        and not any(s["flags"] for s in exp_summaries)
    )

    return {
        "schema": SCHEMA,
        "market": {
            "as_of": as_of.isoformat(),
            "spot": S,
            "rate_cc": r,
            "dividend_yield_cc": q,
            "day_count_denominator": DAYS_PER_YEAR,
        },
        "config": cfg,
        "summary": {
            "status": "CLEAN" if clean else "FLAGS",
            "quotes_read": len(rows),
            "quotes_dropped": dropped,
            "quotes_kept": len(quotes),
            "iv_solved": sum(1 for x in quotes if x["iv"] is not None),
            "used_in_surface": sum(1 for x in quotes if x["used_in_surface"]),
            "iv_status_counts": status_counts,
            "flag_counts": flag_counts,
            "expiries": len(expiries),
        },
        "expiries": exp_summaries,
        "quotes": quotes,
        "grid": {
            "log_moneyness": k_grid,
            "iv": {e["expiry"]: grid_iv[e["expiry"]] for e in expiries},
            "expiry_order": [e["expiry"] for e in expiries],
        },
        "checks": {
            "put_call_parity": parity,
            "butterfly": {
                "tolerance": cfg["butterfly_tol"],
                "violation_count": len(butterfly_list),
                "violations": butterfly_list[:MAX_LISTED],
            },
            "calendar": {
                "tolerance": cfg["calendar_tol"],
                "violation_count": len(calendar_viol),
                "violations": calendar_viol[:MAX_LISTED],
            },
        },
    }


def json_safe(obj):
    """Replace NaN and infinity with None, so the result is valid strict JSON."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(v) for v in obj]
    return obj


def _finite_or_zero(x) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) else 0.0


def build_surface(
    rows: list[dict], S: float, r: float, q: float, as_of: dt.date, cfg: dict | None = None
) -> dict:
    """Public entry point.

    Missing or non-finite quote fields count as missing; output is strict JSON.
    """
    if not math.isfinite(S) or S <= 0:
        raise ValueError("spot price is missing or not finite")
    clean = [
        {
            "expiry": row["expiry"],
            "strike": _finite_or_zero(row["strike"]),
            "type": row["type"],
            "bid": _finite_or_zero(row["bid"]),
            "ask": _finite_or_zero(row["ask"]),
            "last": _finite_or_zero(row["last"]),
        }
        for row in rows
    ]
    return json_safe(_build_surface(clean, S, r, q, as_of, cfg))
