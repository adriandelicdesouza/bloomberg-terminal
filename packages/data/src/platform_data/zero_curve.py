"""Zero curve from a Treasury par curve, and interpolation to an exact date (#78, D7c).

Method (documented so bond and option pricing can cite it):

- Par yields are percent, bond-equivalent (semiannual) basis, as Treasury publishes.
- Tenors up to 6 months have no coupon before maturity: DF = (1 + y/2)^(-2t).
- From 1 year, the par curve is interpolated linearly in par yield on a semiannual
  grid (0.5, 1.0, ... years) and bootstrapped: a par bond with coupon c prices at 1,
  so DF_n = (1 - c/2 * sum(DF_k, k < n)) / (1 + c/2).
- Zero rates are continuously compounded: z = -ln(DF) / t.
- ``zero_rate(curve, on)`` uses ACT/365 from the curve date and interpolates linearly
  in z; outside the curve it holds the end rate flat and flags ``extrapolated``.

All arithmetic is Decimal. Missing tenors are skipped, never filled with a guess.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext

TWO = Decimal(2)
HALF = Decimal("0.5")
DAYS = Decimal(365)


@dataclass(frozen=True)
class ZeroCurve:
    curve_date: date
    points: tuple[tuple[Decimal, Decimal], ...]  # (years, continuous zero rate)
    source: str


def _interp(xs: list[Decimal], ys: list[Decimal], x: Decimal) -> Decimal:
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    for i in range(1, len(xs)):
        if x == xs[i]:
            return ys[i]
        if x < xs[i]:
            w = (x - xs[i - 1]) / (xs[i] - xs[i - 1])
            return ys[i - 1] + w * (ys[i] - ys[i - 1])
    return ys[-1]


def bootstrap(
    par_percent: Mapping[Decimal, Decimal | None], curve_date: date, source: str
) -> ZeroCurve:
    """``par_percent``: {years: par yield in percent or None}."""
    known = sorted((t, y / 100) for t, y in par_percent.items() if y is not None)
    if len(known) < 2:
        raise ValueError("need at least two par yields to build a curve")
    xs = [t for t, _ in known]
    ys = [y for _, y in known]
    with localcontext() as ctx:
        ctx.prec = 34
        points: list[tuple[Decimal, Decimal]] = []
        for t, y in known:
            if t <= HALF:
                df = (1 + y / TWO) ** (-TWO * t)
                points.append((t, -df.ln() / t))
        if xs[-1] >= 1:
            dfs: list[Decimal] = []
            n = 1
            while (t := HALF * n) <= xs[-1]:
                c = _interp(xs, ys, t)
                if t <= HALF:
                    df = (1 + c / TWO) ** (-TWO * t)
                else:
                    df = (1 - c / TWO * sum(dfs, Decimal(0))) / (1 + c / TWO)
                dfs.append(df)
                if t >= 1:
                    points.append((t, -df.ln() / t))
                n += 1
        points.sort()
        rounded = tuple((t, +z) for t, z in points)
    return ZeroCurve(curve_date, rounded, source)


def year_fraction(start: date, end: date) -> Decimal:
    """ACT/365."""
    return Decimal((end - start).days) / DAYS


def zero_rate(curve: ZeroCurve, on: date) -> tuple[Decimal, frozenset[str]]:
    """Continuous zero rate to ``on`` and flags (``extrapolated`` off the curve)."""
    t = year_fraction(curve.curve_date, on)
    if t <= 0:
        raise ValueError("date must be after the curve date")
    xs = [p[0] for p in curve.points]
    zs = [p[1] for p in curve.points]
    flags = frozenset({"extrapolated"}) if t < xs[0] or t > xs[-1] else frozenset()
    return _interp(xs, zs, t), flags


def discount_factor(curve: ZeroCurve, on: date) -> tuple[Decimal, frozenset[str]]:
    z, flags = zero_rate(curve, on)
    with localcontext() as ctx:
        ctx.prec = 34
        return +(-z * year_fraction(curve.curve_date, on)).exp(), flags
