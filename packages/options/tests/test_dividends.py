"""Dividend schedule builder (#105). Pure inputs, no network, Decimal amounts only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from options_platform.dividends import build_dividend_schedule

# Recorded-style history: quarterly, $0.25 then $0.26 (most recent).
QUARTERLY = [
    (date(2025, 2, 10), Decimal("0.25")),
    (date(2025, 5, 12), Decimal("0.25")),
    (date(2025, 8, 11), Decimal("0.25")),
    (date(2025, 11, 10), Decimal("0.26")),
]
AS_OF = date(2026, 1, 15)


def _kinds(schedule):
    return [(e.ex_date, e.kind) for e in schedule.entries]


def test_history_only_is_passed_through_unchanged() -> None:
    s = build_dividend_schedule(
        "AAPL", QUARTERLY, history_source="yfinance", as_of=AS_OF, horizon_end=AS_OF
    )
    assert all(e.kind == "history" and not e.projected for e in s.entries)
    assert [e.amount for e in s.entries] == [Decimal("0.25")] * 3 + [Decimal("0.26")]
    assert all(e.source == "yfinance" for e in s.entries)


def test_quarterly_frequency_detected_and_projection_uses_last_regular_amount() -> None:
    s = build_dividend_schedule(
        "AAPL",
        QUARTERLY,
        history_source="yfinance",
        as_of=AS_OF,
        horizon_end=date(2026, 8, 31),
    )
    assert s.frequency_per_year == 4
    projected = [e for e in s.entries if e.projected]
    assert [e.ex_date for e in projected] == [
        date(2026, 2, 10),
        date(2026, 5, 10),
        date(2026, 8, 10),
    ]
    # Last regular amount is the most recent history value, not an average.
    assert all(e.amount == Decimal("0.26") for e in projected)
    assert all(isinstance(e.amount, Decimal) for e in projected)
    assert all(e.source == "projection:yfinance-last-regular" for e in projected)
    assert s.regular_amount == Decimal("0.26")


def test_projected_entries_are_never_labelled_announced() -> None:
    s = build_dividend_schedule(
        "AAPL",
        QUARTERLY,
        history_source="yfinance",
        as_of=AS_OF,
        horizon_end=date(2026, 12, 31),
    )
    assert all(e.kind == "projected" for e in s.entries if e.source.startswith("projection"))
    assert not any(e.kind == "announced" for e in s.entries)


def test_announced_entry_is_kept_and_projection_anchors_on_it() -> None:
    announced = [(date(2026, 2, 9), Decimal("0.27"), "issuer-declaration")]
    s = build_dividend_schedule(
        "AAPL",
        QUARTERLY,
        history_source="yfinance",
        as_of=AS_OF,
        horizon_end=date(2026, 8, 31),
        announced=announced,
    )
    kinds = _kinds(s)
    assert (date(2026, 2, 9), "announced") in kinds
    # Projection starts one quarter after the announced date, not after history.
    projected = [e.ex_date for e in s.entries if e.projected]
    assert projected == [date(2026, 5, 9), date(2026, 8, 9)]
    ann = next(e for e in s.entries if e.kind == "announced")
    assert ann.amount == Decimal("0.27") and ann.source == "issuer-declaration"


def test_announced_entry_before_history_is_rejected() -> None:
    with pytest.raises(ValueError):
        build_dividend_schedule(
            "AAPL",
            QUARTERLY,
            history_source="yfinance",
            as_of=AS_OF,
            horizon_end=AS_OF,
            announced=[(date(2025, 6, 1), Decimal("0.1"), "x")],
        )


def test_annual_and_monthly_frequencies() -> None:
    annual = [(date(2023, 3, 1), Decimal("1.00")), (date(2024, 3, 1), Decimal("1.10"))]
    s = build_dividend_schedule(
        "ABC",
        annual,
        history_source="yfinance",
        as_of=date(2024, 6, 1),
        horizon_end=date(2026, 12, 31),
    )
    assert s.frequency_per_year == 1
    assert [e.ex_date for e in s.entries if e.projected] == [
        date(2025, 3, 1),
        date(2026, 3, 1),
    ]

    monthly = [
        (date(2025, 10, 31), Decimal("0.10")),
        (date(2025, 11, 30), Decimal("0.10")),
        (date(2025, 12, 31), Decimal("0.12")),
    ]
    m = build_dividend_schedule(
        "MON",
        monthly,
        history_source="yfinance",
        as_of=date(2026, 1, 5),
        horizon_end=date(2026, 3, 31),
    )
    assert m.frequency_per_year == 12
    # Month-end clamp: each step is anchor + k months, clamped to that month's length.
    assert [e.ex_date for e in m.entries if e.projected] == [
        date(2026, 1, 31),
        date(2026, 2, 28),
        date(2026, 3, 31),
    ]


def test_semiannual_frequency() -> None:
    semi = [
        (date(2025, 1, 15), Decimal("0.5")),
        (date(2025, 7, 15), Decimal("0.5")),
        (date(2026, 1, 15), Decimal("0.5")),
    ]
    s = build_dividend_schedule(
        "SEMI",
        semi,
        history_source="yfinance",
        as_of=date(2026, 2, 1),
        horizon_end=date(2026, 12, 31),
    )
    assert s.frequency_per_year == 2
    assert [e.ex_date for e in s.entries if e.projected] == [date(2026, 7, 15)]


def test_fewer_than_two_history_dividends_means_no_projection() -> None:
    s = build_dividend_schedule(
        "ONE",
        [(date(2026, 1, 10), Decimal("0.2"))],
        history_source="yfinance",
        as_of=AS_OF,
        horizon_end=date(2026, 12, 31),
    )
    assert not any(e.projected for e in s.entries)
    assert s.frequency_per_year is None and s.regular_amount is None
    assert any("fewer than two" in n for n in s.notes)


def test_no_history_and_no_announcement_is_empty() -> None:
    s = build_dividend_schedule(
        "NONE", [], history_source="yfinance", as_of=AS_OF, horizon_end=date(2026, 12, 31)
    )
    assert s.entries == ()


def test_irregular_history_is_not_projected() -> None:
    irregular = [
        (date(2025, 1, 5), Decimal("0.1")),
        (date(2025, 7, 20), Decimal("0.1")),
        (date(2025, 9, 1), Decimal("0.1")),
    ]
    s = build_dividend_schedule(
        "IRR",
        irregular,
        history_source="yfinance",
        as_of=date(2025, 10, 1),
        horizon_end=date(2026, 12, 31),
    )
    # gaps 196 and 43 days: median 119.5 -> quarterly, so this one does project.
    assert s.frequency_per_year == 4
    # gaps 532 and 439 days: median 485 is beyond the annual bound, so no frequency.
    very_irregular = [
        (date(2023, 1, 5), Decimal("0.1")),
        (date(2024, 6, 20), Decimal("0.1")),
        (date(2025, 9, 1), Decimal("0.1")),
    ]
    t = build_dividend_schedule(
        "IRR2",
        very_irregular,
        history_source="yfinance",
        as_of=date(2025, 10, 1),
        horizon_end=date(2026, 12, 31),
    )
    assert t.frequency_per_year is None
    assert not any(e.projected for e in t.entries)


def test_stale_history_is_not_projected() -> None:
    s = build_dividend_schedule(
        "OLD",
        QUARTERLY,
        history_source="yfinance",
        as_of=date(2027, 6, 1),
        horizon_end=date(2027, 12, 31),
    )
    assert not any(e.projected for e in s.entries)
    assert any("stale" in n for n in s.notes)


def test_missing_last_amount_is_not_projected_or_zeroed() -> None:
    hist = QUARTERLY[:-1] + [(date(2025, 11, 10), None)]
    s = build_dividend_schedule(
        "NA", hist, history_source="yfinance", as_of=AS_OF, horizon_end=date(2026, 12, 31)
    )
    assert not any(e.projected for e in s.entries)
    assert s.entries[-1].amount is None


def test_horizon_before_first_period_gives_note_not_projection() -> None:
    s = build_dividend_schedule(
        "Q", QUARTERLY, history_source="yfinance", as_of=AS_OF, horizon_end=date(2026, 1, 20)
    )
    assert not any(e.projected for e in s.entries)
    assert any("no projected dividend" in n for n in s.notes)


def test_float_amounts_are_rejected() -> None:
    with pytest.raises(TypeError):
        build_dividend_schedule(
            "F",
            [(date(2025, 1, 1), 0.25)],
            history_source="yfinance",  # type: ignore[list-item]
            as_of=AS_OF,
            horizon_end=AS_OF,
        )


def test_negative_or_nonfinite_amounts_are_rejected() -> None:
    for bad in (Decimal("-0.1"), Decimal("NaN")):
        with pytest.raises(ValueError):
            build_dividend_schedule(
                "B",
                [(date(2025, 1, 1), bad)],
                history_source="yfinance",
                as_of=AS_OF,
                horizon_end=AS_OF,
            )


def test_duplicate_ex_dates_are_rejected() -> None:
    dup = [(date(2025, 1, 1), Decimal("0.1")), (date(2025, 1, 1), Decimal("0.1"))]
    with pytest.raises(ValueError):
        build_dividend_schedule("D", dup, history_source="yfinance", as_of=AS_OF, horizon_end=AS_OF)


def test_inverted_horizon_is_rejected() -> None:
    with pytest.raises(ValueError):
        build_dividend_schedule(
            "H",
            QUARTERLY,
            history_source="yfinance",
            as_of=AS_OF,
            horizon_end=date(2026, 1, 1),
        )
