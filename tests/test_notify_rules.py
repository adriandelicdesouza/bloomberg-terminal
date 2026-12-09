"""M5 rule tests (#147 threshold, #148 TP/SL, #149 holding). Expectations are
hand-computed."""

import os
from datetime import date
from decimal import Decimal

import pytest

from app.notify.rules.holding import (
    concentration_warning,
    expiry_warning,
    fv_gap_warning,
    stale_mark_warning,
)
from app.notify.rules.threshold import evaluate_threshold
from app.notify.rules.tp_sl import evaluate_tp_sl

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")


# ---- #147 threshold -------------------------------------------------------


@pytest.mark.parametrize(
    "cond,price,expected",
    [
        ({"above": "300"}, "300.01", "triggered"),
        ({"above": "300"}, "300", "armed"),  # strictly above
        ({"below": "95.5"}, "95.49", "triggered"),
        ({"below": "95.5"}, "95.5", "armed"),
    ],
)
def test_price_threshold(cond, price, expected):
    assert evaluate_threshold(cond, price).state == expected


def test_change_pct_uses_absolute_value():
    # |-6.25| = 6.25 > 5 -> triggered; -4 is armed
    assert (
        evaluate_threshold({"change_pct_above": "5"}, "10", "-6.25").state
        == "triggered"
    )
    assert evaluate_threshold({"change_pct_above": "5"}, "10", "-4").state == "armed"


def test_missing_price_is_unavailable_not_armed():
    r = evaluate_threshold({"above": "300"}, None)
    assert (r.state, r.reason) == ("unavailable", "no price")


def test_missing_prev_close_is_unavailable():
    r = evaluate_threshold({"change_pct_above": "5"}, "10", None)
    assert r.state == "unavailable"


def test_decimal_precision_not_float():
    # exact Decimal: 0.30000000000000001 is above 0.3 (a float compare would round it to
    # equal)
    assert (
        evaluate_threshold({"above": "0.3"}, "0.30000000000000001").state == "triggered"
    )
    assert evaluate_threshold({"above": "0.3"}, "0.3").state == "armed"


@pytest.mark.parametrize(
    "cond", [{}, {"above": "1", "below": "2"}, {"sideways": "1"}, {"above": "abc"}]
)
def test_bad_condition_is_unavailable(cond):
    assert evaluate_threshold(cond, "10").state == "unavailable"


# ---- #148 TP and SL ------------------------------------------------------


def test_long_tp_hit_at_level():
    r = evaluate_tp_sl("long", "110", "90", "110", prev_mark="105")
    assert (r.state, r.detail["level"], r.detail["crossed_from_prev"]) == (
        "hit",
        "tp",
        True,
    )


def test_long_sl_hit_on_gap_down():
    # gap from 100 straight to 85 through SL 90: still a hit, and the crossing was
    # observed
    r = evaluate_tp_sl("long", "110", "90", "85", prev_mark="100")
    assert (r.state, r.detail["level"], r.detail["crossed_from_prev"]) == (
        "hit",
        "sl",
        True,
    )


def test_long_gap_already_beyond_level_is_not_flagged_as_crossing():
    # previous mark already below SL: the warning still fires but crossed_from_prev is
    # False
    r = evaluate_tp_sl("long", "110", "90", "85", prev_mark="88")
    assert r.state == "hit" and r.detail["crossed_from_prev"] is False


def test_long_between_levels_is_ok():
    assert evaluate_tp_sl("long", "110", "90", "100").state == "ok"


def test_short_tp_hit_on_gap_down():
    # short TP is below entry: hit when mark <= 80
    r = evaluate_tp_sl("short", "80", "120", "74", prev_mark="95")
    assert (r.state, r.detail["level"], r.detail["crossed_from_prev"]) == (
        "hit",
        "tp",
        True,
    )


def test_short_sl_hit_on_gap_up():
    r = evaluate_tp_sl("short", "80", "120", "130", prev_mark="110")
    assert (r.state, r.detail["level"], r.detail["crossed_from_prev"]) == (
        "hit",
        "sl",
        True,
    )


def test_missing_mark_is_unavailable():
    assert evaluate_tp_sl("long", "110", "90", None).reason == "no mark"


def test_no_levels_is_unavailable():
    assert evaluate_tp_sl("long", None, None, "100").state == "unavailable"


def test_inconsistent_levels_both_hit_is_unavailable_not_a_guess():
    # long with tp 90 and sl 110 (inverted): mark 100 satisfies both
    assert evaluate_tp_sl("long", "90", "110", "100").state == "unavailable"


def test_bad_direction_unavailable():
    assert evaluate_tp_sl("flat", "1", "2", "1.5").state == "unavailable"


# ---- #149 holding warnings ----------------------------------------------


def test_expiry_within_window_inclusive():
    r = expiry_warning(date(2026, 12, 20), date(2026, 12, 7), 14)
    assert (r.state, r.detail["days"]) == ("warning", 13)  # 13 calendar days
    assert (
        expiry_warning(date(2026, 12, 21), date(2026, 12, 7), 14).state == "warning"
    )  # 14 == window
    assert (
        expiry_warning(date(2026, 12, 22), date(2026, 12, 7), 14).state == "ok"
    )  # 15 > window


def test_expiry_missing_unavailable():
    assert expiry_warning(None, date(2026, 12, 7), 14).state == "unavailable"


def test_concentration_exact_weight():
    # 25000 / 200000 = 12.5% against a 10% target -> warning
    r = concentration_warning("25000", "200000", "10")
    assert (r.state, r.detail["weight_pct"]) == ("warning", Decimal("12.5"))


def test_concentration_at_target_is_ok():
    assert concentration_warning("20000", "200000", "10").state == "ok"  # exactly 10%


def test_concentration_nav_zero_unavailable():
    assert concentration_warning("1", "0", "10").state == "unavailable"


def test_concentration_no_nav_unavailable():
    assert concentration_warning("1", None, "10").state == "unavailable"


def test_stale_mark_age_boundary():
    # 5 days old, max 5 -> ok; 6 days -> warning
    assert stale_mark_warning(date(2026, 12, 2), date(2026, 12, 7), 5).state == "ok"
    r = stale_mark_warning(date(2026, 12, 1), date(2026, 12, 7), 5)
    assert (r.state, r.detail["age_days"]) == ("warning", 6)


def test_stale_mark_missing_is_unavailable_not_fresh():
    assert stale_mark_warning(None, date(2026, 12, 7), 5).state == "unavailable"


def test_fv_gap_percent():
    # mark 108, FV 100 -> gap 8%; limit 5% -> warning
    r = fv_gap_warning("108", "100", "5")
    assert (r.state, r.detail["gap_pct"]) == ("warning", Decimal("8"))


def test_fv_gap_negative_side_and_within_limit():
    # mark 97, FV 100 -> -3%, within 5% -> ok
    r = fv_gap_warning("97", "100", "5")
    assert (r.state, r.detail["gap_pct"]) == ("ok", Decimal("-3"))


def test_fv_gap_zero_fv_unavailable():
    assert fv_gap_warning("97", "0", "5").state == "unavailable"


@pytest.mark.skipif(not DB_URL, reason="set PF_TEST_DATABASE_URL (migrated to head)")
def test_threshold_rule_roundtrip_in_postgres():
    import json

    import psycopg

    from app.notify.core import create_rule

    conn = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    try:
        rule = create_rule(conn, "threshold", "AAPL", {"above": "300"})
        cond = conn.execute(
            "SELECT condition FROM notify.rules WHERE id = %s", (rule,)
        ).fetchone()[0]
        assert json.loads(json.dumps(cond)) == {"above": "300"}
        assert evaluate_threshold(cond, "301").state == "triggered"
    finally:
        conn.rollback()
        conn.close()
