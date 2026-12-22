"""Trading multiples for comparable companies and precedent transactions (issue #719).

Pure Decimal arithmetic, stdlib only. Nothing here fetches data: the caller supplies
the fundamentals, each with its source and as-of date. A missing input gives a
multiple of ``None`` with the reason, never zero. A denominator that is zero or
negative gives ``None`` with reason ``n/m`` (not meaningful), as is standard for
EV/EBITDA and P/E.

Definitions (all USD; money in units, not millions):
* Market cap = price x diluted shares.
* Enterprise value (EV) = market cap + total debt - cash.
* EV/EBITDA = EV / LTM EBITDA.   EV/Sales = EV / LTM revenue.   P/E = price / LTM diluted EPS.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Any

PRECISION = 34
MULTIPLE_QUANT = Decimal("0.01")
STAT_NAMES = ("median", "mean", "high", "low")

PEER_MULTIPLES = ("EV/EBITDA", "P/E", "EV/Sales")


@dataclass(frozen=True, slots=True)
class Fundamentals:
    """One company's inputs for the peer table. Every number may be missing (None)."""

    ticker: str
    price: Decimal | None
    diluted_shares: Decimal | None
    total_debt: Decimal | None
    cash: Decimal | None
    ltm_revenue: Decimal | None
    ltm_ebitda: Decimal | None
    ltm_eps: Decimal | None
    source: str
    as_of: str | None


@dataclass(frozen=True, slots=True)
class Multiple:
    name: str
    value: Decimal | None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class Deal:
    """A manually entered precedent transaction. Money in units of the same currency."""

    target: str
    announced: str
    enterprise_value: Decimal
    ltm_revenue: Decimal | None
    ltm_ebitda: Decimal | None
    source: str
    as_of: str


def _div(numerator: Decimal, denominator: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ctx.rounding = ROUND_HALF_EVEN
        return (numerator / denominator).quantize(MULTIPLE_QUANT)


def _ratio(
    name: str, numerator: Decimal | None, denominator: Decimal | None, missing: Sequence[str]
) -> Multiple:
    if missing:
        return Multiple(name, None, "missing: " + ", ".join(missing))
    assert numerator is not None and denominator is not None
    if denominator <= 0:
        return Multiple(name, None, "n/m: denominator is zero or negative")
    return Multiple(name, _div(numerator, denominator))


def enterprise_value(f: Fundamentals) -> Decimal | None:
    """Market cap + debt - cash, or None when any input is missing."""
    if None in (f.price, f.diluted_shares, f.total_debt, f.cash):
        return None
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return f.price * f.diluted_shares + f.total_debt - f.cash  # type: ignore[operator]


def _missing(pairs: Iterable[tuple[str, object]]) -> list[str]:
    return [name for name, value in pairs if value is None]


def peer_multiples(f: Fundamentals) -> dict[str, Multiple]:
    """EV/EBITDA, P/E and EV/Sales for one company, each with its reason when unavailable."""
    ev = enterprise_value(f)
    ev_missing = _missing(
        [
            ("price", f.price),
            ("diluted shares", f.diluted_shares),
            ("total debt", f.total_debt),
            ("cash", f.cash),
        ]
    )
    return {
        "EV/EBITDA": _ratio(
            "EV/EBITDA", ev, f.ltm_ebitda, ev_missing + _missing([("LTM EBITDA", f.ltm_ebitda)])
        ),
        "P/E": _ratio(
            "P/E",
            f.price,
            f.ltm_eps,
            _missing([("price", f.price), ("LTM diluted EPS", f.ltm_eps)]),
        ),
        "EV/Sales": _ratio(
            "EV/Sales", ev, f.ltm_revenue, ev_missing + _missing([("LTM revenue", f.ltm_revenue)])
        ),
    }


def precedent_multiples(deal: Deal) -> dict[str, Multiple]:
    """EV/LTM revenue and EV/LTM EBITDA for a precedent transaction."""
    return {
        "EV/LTM revenue": _ratio(
            "EV/LTM revenue",
            deal.enterprise_value,
            deal.ltm_revenue,
            _missing([("LTM revenue", deal.ltm_revenue)]),
        ),
        "EV/LTM EBITDA": _ratio(
            "EV/LTM EBITDA",
            deal.enterprise_value,
            deal.ltm_ebitda,
            _missing([("LTM EBITDA", deal.ltm_ebitda)]),
        ),
    }


def summarize(values: Sequence[Decimal]) -> dict[str, Any]:
    """Median, mean, high and low of the available values. Empty input gives all None."""
    if not values:
        return {"median": None, "mean": None, "high": None, "low": None, "count": 0}
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    median = ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    with localcontext() as ctx:
        ctx.prec = PRECISION
        mean = sum(ordered, Decimal(0)) / n
    return {
        "median": median.quantize(MULTIPLE_QUANT, ROUND_HALF_EVEN),
        "mean": mean.quantize(MULTIPLE_QUANT, ROUND_HALF_EVEN),
        "high": ordered[-1].quantize(MULTIPLE_QUANT),
        "low": ordered[0].quantize(MULTIPLE_QUANT),
        "count": n,
    }


def peer_table(
    rows: Mapping[str, Fundamentals],
) -> tuple[dict[str, dict[str, Multiple]], dict[str, dict[str, Any]]]:
    """Multiples per ticker and summary statistics per multiple name over the peers given."""
    table = {ticker: peer_multiples(f) for ticker, f in rows.items()}
    stats: dict[str, dict[str, Any]] = {}
    for name in PEER_MULTIPLES:
        values = [m[name].value for m in table.values() if m[name].value is not None]
        stats[name] = summarize(values)
    return table, stats
