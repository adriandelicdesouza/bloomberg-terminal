"""Valuation defaults and small shared formulas (issues #4, #5, #12, #17).

The classic DCF (main.py) and the valuation engine (engine_api.py) both read these
values, so a
number such as terminal growth or the debt spread is set in one place. The nd_geometry
package
model keeps its own copies of a few of them (terminal growth, ERP, default tax rate);
tests/test_valuation_defaults.py fails if those drift from the values here.

Units: module constants are percentages (2.0 means 2%) because the classic DCF API and
UI work
in percent. The formula helpers take and return fractions (0.02), as the engine does.

Documented difference (not unified): net debt. The classic DCF subtracts long-term
marketable
securities as cash-like (yfinance balance sheet); the engine uses cash and short-term
investments from SEC filings only. Both pages say so (NET_DEBT_NOTE).
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable

log = logging.getLogger("terminal")

# ── Defaults (percent) ───────────────────────────────────────────────────────
TERMINAL_GROWTH = (
    2.0  # nd_geometry filings.py: terminal_growth base 0.02 (range 0.01-0.03)
)
TERMINAL_GROWTH_RANGE = (1.0, 3.0)
TERMINAL_GROWTH_BOUNDS = (
    -2.0,
    5.0,
)  # accepted by the calculator; outside this it is refused (#6)
# Damodaran implied ERP for the S&P 500, 4.23% at the start of 2026; nd_geometry dcf.py
# erp base
ERP = 4.25
DEBT_SPREAD = 1.5  # cost of debt = risk-free + spread; engine range 0.75-3.5
RISK_FREE_FALLBACK = 4.5  # used only when neither FRED DGS10 nor ^TNX answers
DEFAULT_TAX_RATE = (
    25.0  # US federal 21% plus state; nd_geometry filings.py tax_rate base 0.25
)
TAX_RATE_CLIP = (0.0, 40.0)  # normalised tax rate is held inside this range
TAX_ANOMALY_MAX = 50.0  # effective rates above this are treated as one-off events
TAX_MIN_YEARS = 3  # fewer usable years than this: blend toward the default
TAX_LOOKBACK = 5  # most recent usable years used for the normalised rate
MAX_DEBT_WEIGHT = (
    0.5  # above this a flat credit spread is wrong; the weight is capped and flagged
)
BETA_BOUNDS = (0.5, 2.0)  # Blume-adjusted beta is held inside this range

NET_DEBT_NOTE = (
    "Net debt in the classic DCF = total debt - cash and short-term investments - "
    "long-term "
    "marketable securities (yfinance balance sheet). The Valuation Engine uses debt - "
    "cash and "
    "short-term investments from SEC filings, so it does not subtract long-term "
    "securities."
)


# ── Beta ─────────────────────────────────────────────────────────────────────
def blume_beta(raw: float | None) -> tuple[float, str]:
    """Blume-adjusted beta (0.67 b + 0.33), held to BETA_BOUNDS. Returns (beta,
    note)."""
    try:
        b = float(raw) if raw is not None else None
    except (TypeError, ValueError):
        b = None
    if b is None or not math.isfinite(b) or not 0 < b < 4:
        return 1.0, "beta unavailable or implausible; 1.0 assumed"
    adj = min(max(0.67 * b + 0.33, BETA_BOUNDS[0]), BETA_BOUNDS[1])
    return adj, f"Yahoo 5y monthly beta {b:.2f}, Blume-adjusted to {adj:.2f}"


# ── Risk-free rate ───────────────────────────────────────────────────────────
_RF_CACHE: dict[str, tuple[float, tuple[float, str]]] = {}
_RF_TTL = 6 * 3600


def fred_dgs10() -> float | None:
    """Latest US 10-year Treasury constant-maturity yield (percent) from FRED's public
    CSV."""
    import urllib.request

    url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10"
    with urllib.request.urlopen(url, timeout=10) as r:
        lines = r.read().decode().strip().split("\n")[1:]
    for line in reversed(lines):
        parts = line.split(",")
        if len(parts) == 2 and parts[1].strip() not in ("", "."):
            return float(parts[1])
    return None


def _tnx() -> float | None:
    import yfinance as yf

    return float(yf.Ticker("^TNX").fast_info["lastPrice"])


def risk_free_rate(
    fred: Callable[[], float | None] | None = fred_dgs10,
    tnx: Callable[[], float | None] | None = _tnx,
) -> tuple[float, str]:
    """US 10-year Treasury yield in percent, with its source.

    FRED DGS10 (official daily close) first, then Yahoo ^TNX, then RISK_FREE_FALLBACK.
    `fred` returns the latest DGS10 value in percent or None. Cached for 6 hours.
    """
    hit = _RF_CACHE.get("rf")
    if hit and time.time() - hit[0] < _RF_TTL:
        return hit[1]
    out: tuple[float, str] | None = None
    for name, fn in (("FRED DGS10", fred), ("Yahoo ^TNX", tnx)):
        if fn is None:
            continue
        try:
            v = fn()
        except Exception as exc:  # network or parsing: try the next source
            log.warning(f"risk-free source {name} failed: {exc}")
            continue
        if v is not None and math.isfinite(v) and 0.5 < v < 12:
            out = (float(v), f"US 10y Treasury {v:.2f}% ({name})")
            break
    if out is None:
        return (
            RISK_FREE_FALLBACK,
            f"US 10y Treasury unavailable; {RISK_FREE_FALLBACK}% assumed",
        )
    _RF_CACHE["rf"] = (time.time(), out)
    return out


# ── WACC (#4) ────────────────────────────────────────────────────────────────
def wacc(
    rf: float,
    beta: float,
    erp: float,
    spread: float,
    tax: float,
    market_cap: float | None,
    debt: float | None,
) -> dict:
    """WACC from CAPM cost of equity and after-tax cost of debt, weighted by market
    values.

    All rates are fractions. With no debt the WACC equals the cost of equity. The debt
    weight
    is capped at MAX_DEBT_WEIGHT and flagged when the cap binds.
    """
    ke = rf + beta * erp
    kd_pre = rf + spread
    kd = kd_pre * (1 - tax)
    mcap = float(market_cap or 0.0)
    d = max(float(debt or 0.0), 0.0)
    raw_wd = d / (d + mcap) if (d + mcap) > 0 else 0.0
    wd = min(raw_wd, MAX_DEBT_WEIGHT)
    flags = ["high_leverage"] if raw_wd > MAX_DEBT_WEIGHT else []
    return {
        "wacc": (1 - wd) * ke + wd * kd,
        "cost_of_equity": ke,
        "cost_of_debt_pre_tax": kd_pre,
        "cost_of_debt_after_tax": kd,
        "equity_weight": 1 - wd,
        "debt_weight": wd,
        "debt_weight_uncapped": raw_wd,
        "flags": flags,
    }


# ── Tax (#5) ─────────────────────────────────────────────────────────────────
def normalized_tax_rate(years: list[tuple[str, float | None, float | None]]) -> dict:
    """Normalised tax rate (percent) for a long-run DCF from (year, tax provision,
    pretax income).

    A year is usable when pretax income is positive, the provision is known, and the
    effective
    rate lies in [0, TAX_ANOMALY_MAX]. Loss years, tax benefits and one-off spikes are
    excluded
    and listed with the reason. The rate is the median of the last TAX_LOOKBACK usable
    years,
    held inside TAX_RATE_CLIP. With fewer than TAX_MIN_YEARS usable years the median is
    blended
    toward DEFAULT_TAX_RATE (one usable year counts one third); with none, the default
    is used.
    """
    usable: list[tuple[str, float]] = []
    excluded: list[dict] = []
    for year, tax, pretax in years:
        if tax is None or pretax is None:
            excluded.append(
                {"year": year, "rate": None, "reason": "missing tax or pretax income"}
            )
            continue
        if pretax <= 0:
            excluded.append(
                {
                    "year": year,
                    "rate": None,
                    "reason": "pretax loss" if pretax < 0 else "zero pretax income",
                }
            )
            continue
        rate = tax / pretax * 100
        if rate < 0:
            excluded.append(
                {
                    "year": year,
                    "rate": round(rate, 1),
                    "reason": "tax benefit (negative rate)",
                }
            )
        elif rate > TAX_ANOMALY_MAX:
            excluded.append(
                {
                    "year": year,
                    "rate": round(rate, 1),
                    "reason": f"above {TAX_ANOMALY_MAX:.0f}% (one-off)",
                }
            )
        else:
            usable.append((year, rate))
    recent = [r for _, r in sorted(usable, key=lambda t: int(t[0]))[-TAX_LOOKBACK:]]
    if not recent:
        return {
            "rate": DEFAULT_TAX_RATE,
            "method": "default",
            "used_years": [],
            "excluded": excluded,
            "note": f"no usable tax history; {DEFAULT_TAX_RATE:.0f}% assumed",
        }
    s = sorted(recent)
    mid = len(s) // 2
    med = s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2
    method = "median"
    if len(recent) < TAX_MIN_YEARS:
        w = len(recent) / TAX_MIN_YEARS
        med = w * med + (1 - w) * DEFAULT_TAX_RATE
        method = "median blended toward default"
    rate = min(max(med, TAX_RATE_CLIP[0]), TAX_RATE_CLIP[1])
    used = [y for y, _ in sorted(usable, key=lambda t: int(t[0]))[-TAX_LOOKBACK:]]
    return {
        "rate": rate,
        "method": method,
        "used_years": used,
        "excluded": excluded,
        "note": f"{method} of {len(recent)} usable year(s), "
        f"held to {TAX_RATE_CLIP[0]:.0f}-{TAX_RATE_CLIP[1]:.0f}%",
    }
