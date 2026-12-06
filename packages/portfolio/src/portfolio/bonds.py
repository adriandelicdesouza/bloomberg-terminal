"""Bond pricing on the Treasury zero curve (D9, issue #103).

``BondPricer.price(bond, on)`` returns clean and dirty price, accrued interest, yield to
maturity, modified duration, convexity and DV01, per 100 of face, all Decimal.

- Discounting: each cash flow at DF = exp(-(z(t) + s) * t), t in ACT/365 years from the
  pricing date, z from the zero curve (``platform_data.zero_curve`` or anything with the
  same ``zero_rate``), s the credit spread from ``bond_terms``.
- The spread is used only when ``BOND_CREDIT_SPREAD_ENABLED=1``. Otherwise it is
  ignored and the result is labelled ``spread off``.
- Day count and frequency come from the bond terms: ``ACT/ACT`` (ICMA), ``30/360``
  (US), ``ACT/360``, ``ACT/365``.
- Yield, duration and convexity are street-convention (compounded at the coupon
  frequency, fractional first period). A manual clean price overrides the model and is
  labelled ``manual``; the analytics are then computed from that price.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from typing import Protocol

FLAG = "BOND_CREDIT_SPREAD_ENABLED"
HUNDRED = Decimal(100)
DAY_COUNTS = ("ACT/ACT", "30/360", "ACT/360", "ACT/365")


class ZeroCurveLike(Protocol):
    curve_date: date


@dataclass(frozen=True)
class BondTerms:
    coupon_rate: Decimal  # fraction, 0.0425 = 4.25%
    coupon_frequency: int  # 1, 2, 4 or 12
    day_count: str
    issue_date: date
    maturity_date: date
    credit_spread: Decimal | None = None  # fraction


@dataclass(frozen=True)
class BondPrice:
    clean: Decimal
    dirty: Decimal
    accrued: Decimal
    ytm: Decimal  # fraction
    modified_duration: Decimal
    convexity: Decimal
    dv01: Decimal  # price change per 1 bp, per 100 face
    labels: frozenset[str]
    flags: frozenset[str]


def spread_enabled(env: Mapping[str, str] | None = None) -> bool:
    return (os.environ if env is None else env).get(FLAG, "0").strip() == "1"


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    days = [31, 29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28, 31, 30,
            31, 30, 31, 31, 30, 31, 30, 31][month - 1]  # fmt: skip
    return date(year, month, min(d.day, days))


def schedule(bond: BondTerms, on: date) -> tuple[date, list[date]]:
    """(previous coupon date, coupon dates after ``on``) rolled back from maturity."""
    step = 12 // bond.coupon_frequency
    dates = [bond.maturity_date]
    k = 1
    while dates[-1] > on:
        dates.append(_add_months(bond.maturity_date, -step * k))
        k += 1
    prev = max(dates[-1], bond.issue_date) if dates[-1] <= on else bond.issue_date
    return prev, sorted(d for d in dates if d > on)


def _days_30_360(a: date, b: date) -> int:
    d1, d2 = min(a.day, 30), b.day
    if d1 == 30 and d2 == 31:
        d2 = 30
    return 360 * (b.year - a.year) + 30 * (b.month - a.month) + (d2 - d1)


def accrual_fraction(bond: BondTerms, start: date, on: date, end: date) -> Decimal:
    """Fraction of the coupon period [start, end] accrued at ``on``."""
    dc = bond.day_count.upper()
    if dc == "ACT/ACT":
        return Decimal((on - start).days) / Decimal((end - start).days)
    if dc == "30/360":
        return Decimal(_days_30_360(start, on)) * bond.coupon_frequency / 360
    if dc == "ACT/360":
        return Decimal((on - start).days) * bond.coupon_frequency / 360
    if dc == "ACT/365":
        return Decimal((on - start).days) * bond.coupon_frequency / 365
    raise ValueError(f"unsupported day count {bond.day_count!r}")


class BondPricer:
    def __init__(
        self, curve: ZeroCurveLike, zero_rate, env: Mapping[str, str] | None = None
    ):
        """`zero_rate(curve, on) -> (rate, flags)`, as in platform_data.zero_curve."""
        self._curve = curve
        self._zero_rate = zero_rate
        self._spread_on = spread_enabled(env)

    def price(
        self, bond: BondTerms, on: date, manual_clean: Decimal | None = None
    ) -> BondPrice:
        if not bond.issue_date <= on < bond.maturity_date:
            raise ValueError(
                "pricing date must be on or after issue and before maturity"
            )
        if bond.coupon_frequency not in (1, 2, 4, 12):
            raise ValueError("coupon frequency must be 1, 2, 4 or 12")
        with localcontext() as ctx:
            ctx.prec = 34
            f = Decimal(bond.coupon_frequency)
            coupon = bond.coupon_rate * HUNDRED / f
            prev, flows_at = schedule(bond, on)
            frac = accrual_fraction(bond, prev, on, flows_at[0])
            accrued = coupon * frac
            labels: set[str] = set()
            flags: set[str] = set()
            spread = Decimal(0)
            if bond.credit_spread:
                if self._spread_on:
                    spread = bond.credit_spread
                else:
                    labels.add("spread off")
            cfs = [
                (d, coupon + (HUNDRED if d == bond.maturity_date else 0))
                for d in flows_at
            ]
            if manual_clean is not None:
                dirty = manual_clean + accrued
                labels.add("manual")
            else:
                dirty = Decimal(0)
                for d, cf in cfs:
                    z, zf = self._zero_rate(self._curve, d)
                    flags |= zf
                    t = Decimal((d - on).days) / 365
                    dirty += cf * (-(z + spread) * t).exp()
            # Periods to each flow (street convention): first is the unaccrued fraction.
            taus = [1 - frac + i for i in range(len(cfs))]
            ytm = _solve_yield(dirty, cfs, taus, f)
            base = 1 + ytm / f
            pv = [cf / base**tau for (_, cf), tau in zip(cfs, taus, strict=True)]
            macaulay = sum(
                (tau / f * p for tau, p in zip(taus, pv, strict=True)), Decimal(0)
            )
            macaulay /= dirty
            mod = macaulay / base
            conv = sum(
                (
                    cf * tau * (tau + 1) / base ** (tau + 2)
                    for (_, cf), tau in zip(cfs, taus, strict=True)
                ),
                Decimal(0),
            ) / (dirty * f * f)
            dv01 = mod * dirty / 10000
            q = Decimal("1e-10")
            return BondPrice(
                clean=(dirty - accrued).quantize(q),
                dirty=dirty.quantize(q),
                accrued=accrued.quantize(q),
                ytm=ytm.quantize(q),
                modified_duration=mod.quantize(q),
                convexity=conv.quantize(q),
                dv01=dv01.quantize(q),
                labels=frozenset(labels),
                flags=frozenset(flags),
            )


def _solve_yield(dirty: Decimal, cfs, taus, f: Decimal) -> Decimal:
    """Yield (fraction) such that sum(cf / (1+y/f)^tau) = dirty, by bisection."""

    def pv(y: Decimal) -> Decimal:
        b = 1 + y / f
        return sum(
            (cf / b**tau for (_, cf), tau in zip(cfs, taus, strict=True)), Decimal(0)
        )

    lo, hi = Decimal("-0.5"), Decimal("2")
    for _ in range(200):
        mid = (lo + hi) / 2
        if pv(mid) > dirty:
            lo = mid
        else:
            hi = mid
        if hi - lo < Decimal("1e-16"):
            break
    return (lo + hi) / 2
