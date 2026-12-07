"""Quote-acceptance rule (D34): one spread limit, checked at the boundary."""

import datetime as dt
import math

import pytest

from options_platform.analytics.smile import SmileConfig
from options_platform.analytics.smile import _mid as smile_mid
from options_platform.analytics.vol_diagnostic import DEFAULT_CFG, quote_record
from options_platform.data.quotes import (
    MAX_RELATIVE_SPREAD,
    checked_mid,
    european_lower_bound,
    two_sided_mid,
)
from options_platform.domain import OptionType

AS_OF = dt.date(2026, 12, 7)
EXPIRY = AS_OF + dt.timedelta(days=90)

# bid 7, ask 9: mid 8, spread 2, relative spread exactly 0.25.
BID, ASK_AT_LIMIT = 7.0, 9.0
# ask 9.02: mid 8.01, relative spread 2.02 / 8.01, about 0.2522, just above the limit.
ASK_ABOVE_LIMIT = 9.02


def test_limit_is_quarter_everywhere():
    assert MAX_RELATIVE_SPREAD == 0.25
    assert DEFAULT_CFG["max_rel_spread"] == MAX_RELATIVE_SPREAD
    assert SmileConfig().max_spread_frac == MAX_RELATIVE_SPREAD


def test_checked_mid_accepts_spread_exactly_at_limit():
    mid, reason = checked_mid(BID, ASK_AT_LIMIT, 100.0, 100.0, OptionType.CALL)
    assert reason is None
    assert mid == 8.0


def test_checked_mid_rejects_spread_just_above_limit():
    mid, reason = checked_mid(BID, ASK_ABOVE_LIMIT, 100.0, 100.0, OptionType.CALL)
    assert mid is None
    assert reason == "spread wider than 25% of mid"


def test_two_sided_mid_boundary_matches_checked_mid():
    assert two_sided_mid(BID, ASK_AT_LIMIT)[0] == 8.0
    assert two_sided_mid(BID, ASK_ABOVE_LIMIT)[0] is None


def test_vol_diagnostic_boundary_uses_shared_limit():
    def rec(ask):
        row = {
            "expiry": EXPIRY,
            "strike": 100.0,
            "type": "call",
            "bid": BID,
            "ask": ask,
            "last": 0.0,
        }
        return quote_record(row, 100.0, 0.04, 0.0, AS_OF, DEFAULT_CFG)[0]

    at = rec(ASK_AT_LIMIT)
    assert at["mid_source"] == "mid"
    assert "wide_spread" not in at["flags"]

    above = rec(ASK_ABOVE_LIMIT)
    assert above["mid_source"] != "mid"
    assert "wide_spread" in above["flags"]


def test_smile_mid_boundary_uses_shared_limit():
    cfg = SmileConfig()
    mid, reason = smile_mid(BID, ASK_AT_LIMIT, cfg, 100.0, 100.0, OptionType.CALL)
    assert (mid, reason) == (8.0, None)
    mid, reason = smile_mid(BID, ASK_ABOVE_LIMIT, cfg, 100.0, 100.0, OptionType.CALL)
    assert mid is None and reason is not None


def test_european_bound_accepts_put_below_undiscounted_intrinsic():
    # K=110, S=100, r=5%, T=0.25: discounted bound is about 8.63, undiscounted intrinsic is 10.
    # A mid of 9.0 is a valid European price but is below the American (intrinsic) bound.
    bid, ask = 8.9, 9.1
    assert checked_mid(bid, ask, 100.0, 110.0, OptionType.PUT)[0] is None
    mid, reason = checked_mid(
        bid,
        ask,
        100.0,
        110.0,
        OptionType.PUT,
        exercise="european",
        rate=0.05,
        div_yield=0.0,
        t_years=0.25,
    )
    assert (mid, reason) == (9.0, None)


def test_european_bound_is_inclusive_for_put_and_call():
    kwargs = dict(exercise="european", rate=0.05, div_yield=0.02, t_years=1.0)
    for option_type, strike in ((OptionType.PUT, 120.0), (OptionType.CALL, 80.0)):
        bound = european_lower_bound(100.0, strike, option_type, 0.05, 0.02, 1.0)
        assert bound > 0
        at = checked_mid(bound, bound, 100.0, strike, option_type, **kwargs)
        assert at == (bound, None)
        below = checked_mid(bound - 0.01, bound - 0.01, 100.0, strike, option_type, **kwargs)
        assert below == (None, "mid below European lower bound")


def test_european_bound_formulas():
    # Call: S e^{-qT} - K e^{-rT}; put: K e^{-rT} - S e^{-qT}; both floored at zero.
    df_r, df_q = math.exp(-0.05), math.exp(-0.02)
    assert european_lower_bound(100.0, 80.0, OptionType.CALL, 0.05, 0.02, 1.0) == pytest.approx(
        100 * df_q - 80 * df_r
    )
    assert european_lower_bound(100.0, 120.0, OptionType.PUT, 0.05, 0.02, 1.0) == pytest.approx(
        120 * df_r - 100 * df_q
    )
    assert european_lower_bound(100.0, 50.0, OptionType.PUT, 0.05, 0.02, 1.0) == 0.0


def test_european_requires_time_to_expiry():
    with pytest.raises(ValueError):
        checked_mid(1.0, 1.1, 100.0, 100.0, OptionType.CALL, exercise="european")
