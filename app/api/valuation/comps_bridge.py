"""Peer-implied value per share and the comps-versus-DCF bridge (#744).

All maths is Decimal. For each peer multiple the p25, median and p75 (linear
interpolation between ranks) are applied to the subject's own metric:

* EV/EBITDA, EV/Sales: implied EV = multiple x metric; equity = EV - debt + cash.
* P/E: implied price = multiple x LTM diluted EPS.

Per share = equity / diluted shares. A missing or non-positive metric, or an implied
equity value that is not positive, gives "unavailable" with the reason, never a zero.
The DCF figures are passed in from ``erp_engine``; nothing here values a company by DCF.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Any

from erp_engine.multiples import PEER_MULTIPLES, Fundamentals

PRECISION = 34
PER_SHARE_QUANT = Decimal("0.0001")
PCT_QUANT = Decimal("0.01")
QUARTILES = (
    ("p25", Decimal("0.25")),
    ("median", Decimal("0.5")),
    ("p75", Decimal("0.75")),
)


def percentile(values: Sequence[Decimal], q: Decimal) -> Decimal | None:
    """Linear-interpolated percentile (q in 0..1). None for empty input."""
    if not values:
        return None
    ordered = sorted(values)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        pos = (len(ordered) - 1) * q
        lo = int(pos)
        hi = min(lo + 1, len(ordered) - 1)
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def _implied_per_share(
    name: str, mult: Decimal, f: Fundamentals
) -> tuple[Decimal | None, str | None]:
    if name == "P/E":
        if f.ltm_eps is None or f.ltm_eps <= 0:
            return None, "subject LTM diluted EPS missing or not positive"
        return mult * f.ltm_eps, None
    metric = f.ltm_ebitda if name == "EV/EBITDA" else f.ltm_revenue
    label = "LTM EBITDA" if name == "EV/EBITDA" else "LTM revenue"
    if metric is None or metric <= 0:
        return None, f"subject {label} missing or not positive"
    if f.total_debt is None or f.cash is None or f.diluted_shares is None:
        return None, "subject debt, cash or diluted shares missing"
    if f.diluted_shares <= 0:
        return None, "subject diluted shares not positive"
    with localcontext() as ctx:
        ctx.prec = PRECISION
        equity = mult * metric - f.total_debt + f.cash
        if equity <= 0:
            return None, "implied equity value is not positive (n/m)"
        return equity / f.diluted_shares, None


def implied_values(
    subject: Fundamentals, per_multiple: dict[str, list[Decimal]]
) -> dict[str, dict[str, Any]]:
    """Implied equity value per share at the peer p25, median and p75, per multiple."""
    out: dict[str, dict[str, Any]] = {}
    for name in PEER_MULTIPLES:
        values = per_multiple.get(name, [])
        if not values:
            out[name] = {
                "status": "unavailable",
                "reason": "no peer multiples",
                "count": 0,
            }
            continue
        entry: dict[str, Any] = {"status": "ok", "count": len(values)}
        for key, q in QUARTILES:
            mult = percentile(values, q)
            assert mult is not None
            ps, reason = _implied_per_share(name, mult, subject)
            if ps is None:
                entry = {
                    "status": "unavailable",
                    "reason": reason,
                    "count": len(values),
                }
                break
            entry[key] = str(ps.quantize(PER_SHARE_QUANT, ROUND_HALF_EVEN))
        out[name] = entry
    return out


def premium_pct(implied: str, fair_value: Decimal) -> str | None:
    """Implied value against the DCF fair value, in percent units. None if fair is 0."""
    if fair_value == 0:
        return None
    with localcontext() as ctx:
        ctx.prec = PRECISION
        pct = (Decimal(implied) / fair_value - 1) * 100
        return str(pct.quantize(PCT_QUANT, ROUND_HALF_EVEN))


def bridge(
    subject: Fundamentals,
    per_multiple: dict[str, list[Decimal]],
    dcf: dict[str, Any],
) -> dict[str, Any]:
    """Comps implied values beside the DCF fair value and belief band.

    ``dcf`` is ``{"status": "ok", "fair_value", "p10", "p90", "source", "as_of"}``
    (strings; p10 and p90 may be None) or ``{"status": "unavailable", "reason"}``.
    """
    implied = implied_values(subject, per_multiple)
    if dcf.get("status") == "ok":
        fair = Decimal(dcf["fair_value"])
        for entry in implied.values():
            if entry["status"] == "ok":
                entry["median_vs_dcf_pct"] = premium_pct(entry["median"], fair)
    return {"dcf": dcf, "implied": implied}
