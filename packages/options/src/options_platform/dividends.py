"""Discrete cash-dividend schedule per underlying (#105, D19a.4).

A schedule lists ``(ex_date, amount, source, kind)`` entries. ``kind`` is one of:

* ``history``: a past dividend from the data source (the yfinance adapter, D32);
* ``announced``: a dividend the caller supplies as declared, with its source;
* ``projected``: an estimate built by the rule below. Never presented as announced.

Projection rule (stated explicitly, and tested):

1. Use the history only. Sort it by ex-date. Frequency comes from the median gap in days
   between the last five history ex-dates (last four gaps). Map the median to a yearly
   count: <= 45 days is monthly (12), <= 120 quarterly (4), <= 240 semi-annual (2),
   <= 400 annual (1). Anything else, or fewer than two history dividends, means no
   frequency and no projection.
2. The regular amount is the amount of the most recent history dividend, unchanged.
   Projection never grows it and never averages it.
3. Stop projecting when the last history ex-date is older than two periods before
   ``as_of``. A payer that has stopped is not assumed to resume.
4. Anchor on the latest known ex-date, announced or history. Add one period at a time
   (12 / freq months, same day of month, clamped to month end) while the date is on or
   before ``horizon_end``. Each projected entry uses the regular amount.

Amounts are ``Decimal`` (or ``None`` when the source reported no value). Nothing is
float. ``None`` is never turned into zero, and the projection is never given an amount
it does not have.

This module is pure: it takes plain tuples and imports nothing from ``platform_data``.
The caller maps ``DividendRecord`` rows to ``history`` tuples.
"""

from __future__ import annotations

import calendar
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from statistics import median
from typing import Literal

Kind = Literal["history", "announced", "projected"]

#: Median gap (days) upper bounds mapped to dividends per year, checked in order.
_FREQ_BOUNDS: tuple[tuple[float, int], ...] = ((45, 12), (120, 4), (240, 2), (400, 1))
_GAP_WINDOW = 5  # last five history ex-dates give at most four gaps


@dataclass(frozen=True, slots=True)
class DividendEntry:
    ex_date: date
    amount: Decimal | None
    source: str
    kind: Kind

    @property
    def projected(self) -> bool:
        return self.kind == "projected"


@dataclass(frozen=True, slots=True)
class DividendSchedule:
    instrument: str
    as_of: date
    horizon_end: date
    entries: tuple[DividendEntry, ...]
    frequency_per_year: int | None
    regular_amount: Decimal | None
    notes: tuple[str, ...] = field(default_factory=tuple)


def _check_amount(amount: object, where: str) -> Decimal | None:
    if amount is None:
        return None
    if not isinstance(amount, Decimal):
        raise TypeError(f"{where}: amount must be Decimal, got {type(amount).__name__}")
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{where}: amount must be finite and non-negative")
    return amount


def _add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _frequency(gaps: Sequence[float]) -> int | None:
    typical = median(gaps)
    for bound, per_year in _FREQ_BOUNDS:
        if typical <= bound:
            return per_year
    return None


def build_dividend_schedule(
    instrument: str,
    history: Sequence[tuple[date, Decimal | None]],
    *,
    history_source: str,
    as_of: date,
    horizon_end: date,
    announced: Sequence[tuple[date, Decimal | None, str]] = (),
) -> DividendSchedule:
    """Build the schedule for ``instrument``.

    ``history`` holds ``(ex_date, amount)`` pairs from ``history_source``. ``announced``
    holds ``(ex_date, amount, source)`` for declared dividends. Each announced ex-date
    must be after the last history ex-date, and no ex-date may repeat. Raises
    ``ValueError`` or ``TypeError`` on bad input.
    """
    if not instrument:
        raise ValueError("instrument is required")
    if horizon_end < as_of:
        raise ValueError("horizon_end before as_of")

    hist = sorted(((d, _check_amount(a, f"history {d}")) for d, a in history), key=lambda t: t[0])
    if len({d for d, _ in hist}) != len(hist):
        raise ValueError("duplicate history ex-date")
    ann = sorted(
        ((d, _check_amount(a, f"announced {d}"), src) for d, a, src in announced),
        key=lambda t: t[0],
    )
    if len({d for d, _, _ in ann}) != len(ann):
        raise ValueError("duplicate announced ex-date")
    if hist and ann and ann[0][0] <= hist[-1][0]:
        raise ValueError("announced ex-date must be after the last history ex-date")

    notes: list[str] = []
    entries: list[DividendEntry] = [DividendEntry(d, a, history_source, "history") for d, a in hist]
    entries += [DividendEntry(d, a, src, "announced") for d, a, src in ann]

    frequency: int | None = None
    regular: Decimal | None = None
    if len(hist) < 2:
        notes.append("fewer than two history dividends: no projection")
    else:
        recent = [d for d, _ in hist[-_GAP_WINDOW:]]
        gaps = [(b - a).days for a, b in zip(recent, recent[1:], strict=False)]
        frequency = _frequency(gaps)
        if frequency is None:
            notes.append("irregular history (median gap too long): no projection")
        else:
            last_hist_date, regular = hist[-1]
            period_days = 365 / frequency
            if (as_of - last_hist_date).days > 2 * period_days:
                notes.append("last history dividend is stale: no projection")
                frequency = None
            elif regular is None:
                notes.append("last history dividend has no amount: no projection")
                frequency = None

    if frequency is not None and regular is not None:
        anchor = max([hist[-1][0]] + [d for d, _, _ in ann])
        step = 12 // frequency
        k = 1
        while True:
            projected_date = _add_months(anchor, step * k)
            if projected_date > horizon_end:
                break
            entries.append(
                DividendEntry(
                    projected_date,
                    regular,
                    f"projection:{history_source}-last-regular",
                    "projected",
                )
            )
            k += 1
        if k == 1:
            notes.append("no projected dividend falls before horizon_end")

    entries.sort(key=lambda e: (e.ex_date, e.kind))
    return DividendSchedule(
        instrument=instrument,
        as_of=as_of,
        horizon_end=horizon_end,
        entries=tuple(entries),
        frequency_per_year=frequency,
        regular_amount=regular if frequency is not None else None,
        notes=tuple(notes),
    )
