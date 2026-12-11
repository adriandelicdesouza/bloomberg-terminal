"""Confluence verdict (app/api/valuation/confluence.py): pure rules, no database.

Replaces the legacy three-status count. A family with no data is left out, never
counted as neutral. The verdict needs a weighted score past the threshold and
agreement across the scored families.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from app.api.valuation import confluence as c


def fam(key: str, score: str | None) -> c.Family:
    return c.Family(key, None if score is None else D(score))


@pytest.mark.parametrize(
    "gap,expected",
    [("0.5", "1"), ("-0.5", "-1"), ("0.25", "0.5"), ("2", "1")],
)
def test_valuation_score_is_clipped_and_linear(gap, expected):
    assert c.valuation_score(D(gap)) == D(expected)


def test_belief_score_is_long_below_the_median_and_capped():
    assert c.belief_score(D("80"), D("80"), D("100"), D("120")) == D("1")
    assert c.belief_score(D("120"), D("80"), D("100"), D("120")) == D("-1")
    assert c.belief_score(D("100"), D("80"), D("100"), D("120")) == D("0")
    assert c.belief_score(D("50"), D("80"), D("100"), D("120")) == D("1")


def test_trend_and_momentum_scale_to_their_full_move():
    assert c.trend_score(D("0.10")) == D("1")
    assert c.trend_score(D("-0.05")) == D("-0.5")
    assert c.momentum_score(D("0.25")) == D("1")
    assert c.momentum_score(D("-1")) == D("-1")


def test_all_families_agree_long():
    v = c.combine(
        [fam("valuation", "0.8"), fam("trend", "0.6"), fam("momentum", "0.7")]
    )
    assert v.verdict == "LONG"
    assert v.agreement == D("1")
    assert v.scored == 3


def test_disagreement_is_neutral_even_with_a_strong_composite():
    # Two families strongly long, two strongly short: agreement 50%, below the minimum.
    v = c.combine(
        [
            fam("valuation", "0.9"),
            fam("belief", "0.9"),
            fam("trend", "-0.9"),
            fam("momentum", "-0.9"),
        ]
    )
    assert v.verdict == "NEUTRAL"


def test_weak_composite_is_neutral():
    v = c.combine(
        [fam("valuation", "0.1"), fam("trend", "0.1"), fam("momentum", "0.1")]
    )
    assert v.verdict == "NEUTRAL"


def test_missing_families_are_left_out_not_counted_as_neutral():
    # Two families scored and agreeing; the other two have no data. Still LONG on two.
    v = c.combine(
        [
            fam("valuation", "0.8"),
            fam("belief", None),
            fam("trend", "0.6"),
            fam("momentum", None),
        ]
    )
    assert v.verdict == "LONG"
    assert v.scored == 2 and v.total == 4


def test_fewer_than_two_scored_families_is_insufficient_data():
    v = c.combine([fam("valuation", "0.9"), fam("belief", None), fam("trend", None)])
    assert v.verdict == "INSUFFICIENT DATA"
    assert v.composite is None and v.agreement is None


def test_short_verdict_mirrors_long():
    v = c.combine(
        [fam("valuation", "-0.8"), fam("trend", "-0.6"), fam("momentum", "-0.7")]
    )
    assert v.verdict == "SHORT"


def test_weights_are_stated_and_sum_to_one():
    assert sum(c.WEIGHTS.values()) == D("1.00")
