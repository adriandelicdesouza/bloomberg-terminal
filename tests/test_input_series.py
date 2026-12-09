"""CAGR for valuation input history (spec 12, slice 1). Pure tests."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from app.api.valuation.input_series import cagr


def _series(values: list[int]) -> list[tuple[dt.date, D | None]]:
    # Newest first, one year apart.
    return [
        (dt.date(2025 - i, 9, 30), None if v is None else D(v))
        for i, v in enumerate(values)
    ]


def test_five_year_cagr_from_newest_back() -> None:
    rate, base = cagr(_series([1210, 1100, 1000, 900, 800, 700]), 5)
    assert base == "2020-09-30"
    assert round(float(rate), 6) == round((1210 / 700) ** 0.2 - 1, 6)


def test_short_history_is_unavailable_not_zero() -> None:
    assert cagr(_series([100, 90, 80]), 5) == (None, None)


def test_missing_or_non_positive_end_is_unavailable() -> None:
    assert cagr(_series([None, 90, 80, 70, 60, 50]), 5) == (None, None)
    assert cagr(_series([100, 90, 80, 70, 60, 0]), 5) == (None, None)


def test_histogram_bins_cover_every_value() -> None:
    from app.api.valuation.input_series import histogram

    values = [D(v) for v in (10, 20, 30, 40, 50, 50)]
    bins = histogram(values, bins=5)
    assert sum(n for *_, n in bins) == len(values)
    assert bins[0][0] == D(10) and bins[-1][1] == D(50)


def test_percentile_rank_counts_at_or_below() -> None:
    from app.api.valuation.input_series import percentile_rank

    values = [D(v) for v in (10, 20, 30, 40)]
    assert percentile_rank(values, D(30)) == D(75)
    assert percentile_rank([], D(1)) is None
