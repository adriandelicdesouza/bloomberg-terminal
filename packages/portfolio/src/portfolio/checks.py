"""Portfolio manager risk and compliance checks (PORT tab 4). Pure Decimal, no I/O.

Each check returns a ``CheckResult`` with ``pass``, ``warn``, ``fail`` or ``na`` (the
inputs were not available, so nothing is claimed). Limits are explicit inputs with the
defaults below, stated on the page; none is hidden.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

D = Decimal


@dataclass(frozen=True)
class Limits:
    single_name_pct: Decimal = D(10)  # max weight of one holding, %
    sector_pct: Decimal = D(30)  # max weight of one sector, %
    drift_pct: Decimal = D(5)  # max |current - target| per bucket, points
    drawdown_pct: Decimal = D(15)  # max current drawdown, %
    var_pct: Decimal = D(3)  # max 1-day historical VaR 95%, %
    warn_fraction: Decimal = D("0.8")  # warn at this share of a limit


@dataclass(frozen=True)
class CheckResult:
    id: str
    check: str
    status: str  # pass | warn | fail | na
    message: str


def _level(value: Decimal, limit: Decimal, warn_fraction: Decimal) -> str:
    if value > limit:
        return "fail"
    return "warn" if value > limit * warn_fraction else "pass"


def single_name(weights: Mapping[str, Decimal], lim: Limits) -> CheckResult:
    """Largest single holding weight (%) against the limit."""
    if not weights:
        return CheckResult(
            "single_name", "Single-name concentration", "na", "no weighted holdings"
        )
    name, w = max(weights.items(), key=lambda kv: kv[1])
    return CheckResult(
        "single_name",
        "Single-name concentration",
        _level(w, lim.single_name_pct, lim.warn_fraction),
        f"largest {name} {w:.1f}% (limit {lim.single_name_pct}%)",
    )


def sector_limit(weights: Mapping[str, Decimal], lim: Limits) -> CheckResult:
    """Largest sector weight (%); Unclassified is not a sector."""
    sectors = {k: v for k, v in weights.items() if k != "Unclassified"}
    if not sectors:
        return CheckResult("sector", "Sector limit", "na", "no sector data stored")
    name, w = max(sectors.items(), key=lambda kv: kv[1])
    return CheckResult(
        "sector",
        "Sector limit",
        _level(w, lim.sector_pct, lim.warn_fraction),
        f"largest {name} {w:.1f}% (limit {lim.sector_pct}%)",
    )


def target_drift(
    current: Mapping[str, Decimal], targets: Mapping[str, Decimal], lim: Limits
) -> CheckResult:
    """Largest |current - target| over buckets that have a target, in points."""
    if not targets:
        return CheckResult("drift", "Target allocation drift", "na", "no targets set")
    diffs = {b: current.get(b, D(0)) - t for b, t in targets.items()}
    bucket, diff = max(diffs.items(), key=lambda kv: abs(kv[1]))
    return CheckResult(
        "drift",
        "Target allocation drift",
        _level(abs(diff), lim.drift_pct, lim.warn_fraction),
        f"largest {bucket} {diff:+.1f} pts (limit {lim.drift_pct})",
    )


def drawdown(current_dd_pct: Decimal | None, lim: Limits) -> CheckResult:
    """Current drawdown (a negative %) against the limit."""
    if current_dd_pct is None:
        return CheckResult("drawdown", "Drawdown", "na", "needs NAV history")
    return CheckResult(
        "drawdown",
        "Drawdown",
        _level(-current_dd_pct, lim.drawdown_pct, lim.warn_fraction),
        f"current {current_dd_pct:.1f}% (limit -{lim.drawdown_pct}%)",
    )


def var_check(var_95_pct: Decimal | None, lim: Limits) -> CheckResult:
    """Historical 1-day VaR 95% (a negative %) against the limit."""
    if var_95_pct is None:
        return CheckResult(
            "var", "1-day VaR 95%", "na", "needs 20 or more daily returns"
        )
    return CheckResult(
        "var",
        "1-day VaR 95%",
        _level(-var_95_pct, lim.var_pct, lim.warn_fraction),
        f"{var_95_pct:.2f}% (limit -{lim.var_pct}%)",
    )


def tp_sl_triggers(
    levels: Sequence[tuple[str, Decimal | None, Decimal | None, Decimal | None, str]],
) -> list[CheckResult]:
    """TP/SL status per active paper order.

    ``levels`` are ``(symbol, last, tp, sl, direction)``. A crossed level is ``fail``
    (the worker closes the paper position on its next run); within 2% is ``warn``.
    """
    out: list[CheckResult] = []
    near = D("0.02")
    for sym, last, tp, sl, direction in levels:
        cid, label = f"tpsl-{sym}", f"TP/SL {sym}"
        if last is None or last == 0:
            out.append(CheckResult(cid, label, "na", "no mark stored"))
            continue
        sign = D(1) if direction == "long" else D(-1)
        status, msg = "pass", f"last {last}"
        if sl is not None and sign * (last - sl) <= 0:
            status, msg = "fail", f"SL {sl} crossed (last {last})"
        elif tp is not None and sign * (tp - last) <= 0:
            status, msg = "fail", f"TP {tp} crossed (last {last})"
        elif sl is not None and abs(last - sl) / last <= near:
            status, msg = "warn", f"within 2% of SL {sl} (last {last})"
        elif tp is not None and abs(tp - last) / last <= near:
            status, msg = "warn", f"within 2% of TP {tp} (last {last})"
        out.append(CheckResult(cid, label, status, msg))
    return out
