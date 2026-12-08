"""Volatility smile module: round trips, parity, units, edge cases, and the Streamlit panel."""

import io
import math
from datetime import datetime

import pytest

from options_platform.analytics.smile import (
    DataWarning,
    SmileConfig,
    analyse,
    build_chain,
    chain_from_csv,
    render_text,
)
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price

QUOTE = "2026-11-13T10:00:00"
EXPIRY = "2026-12-18T16:00:00"
SPOT, RATE, DIV = 100.0, 0.04, 0.01
STRIKES = [80 + 2.5 * i for i in range(17)]
HEADER = (
    "quote_date,expiry,strike,call_bid,call_ask,put_bid,put_ask,spot,risk_free_rate,dividend_yield"
)


def _t(expiry=EXPIRY, quote=QUOTE):
    return (datetime.fromisoformat(expiry) - datetime.fromisoformat(quote)).total_seconds() / (
        365 * 24 * 3600
    )


def _vol(k, t=None):
    t = _t() if t is None else t
    f = SPOT * math.exp((RATE - DIV) * t)
    x = math.log(k / f)
    return 0.22 - 0.12 * x + 0.9 * x * x


def _exact_rows(vol_fn=_vol, t=None):
    t = _t() if t is None else t
    rows = []
    for k in STRIKES:
        v = vol_fn(k)
        c = bsm_price(SPOT, k, t, RATE, v, OptionType.CALL, DIV)
        p = bsm_price(SPOT, k, t, RATE, v, OptionType.PUT, DIV)
        rows.append(dict(strike=k, call_bid=c, call_ask=c, put_bid=p, put_ask=p))
    return rows


def _chain(rows, expiry=EXPIRY, quote=QUOTE, spot=SPOT, rate=RATE, div=DIV):
    return build_chain(
        rows, quote_date=quote, expiry=expiry, spot=spot, risk_free_rate=rate, dividend_yield=div
    )


def _csv(rows_text, header=HEADER):
    return io.StringIO(header + "\n" + "\n".join(rows_text) + "\n")


# ---- round trip and parity ------------------------------------------------------------


def test_round_trip_recovers_input_vols_within_1e6():
    result = analyse(_chain(_exact_rows()))
    for row in result.rows:
        assert row.call_iv == pytest.approx(_vol(row.strike), abs=1e-6)
        assert row.put_iv == pytest.approx(_vol(row.strike), abs=1e-6)


def test_parity_is_zero_for_an_arbitrage_free_chain():
    result = analyse(_chain(_exact_rows()))
    gaps = [row.parity_gap for row in result.rows]
    assert max(abs(g) for g in gaps) < 1e-9
    assert all(row.parity_ok for row in result.rows)
    assert not [w for w in result.warnings if "parity" in w.reason]


def test_parity_violation_is_flagged_and_names_the_strike():
    rows = _exact_rows()
    target = next(r for r in rows if r["strike"] == 100.0)
    target["put_bid"] = target["put_ask"] = target["put_bid"] + 1.0  # put 1.00 too expensive
    result = analyse(_chain(rows))
    flagged = [w for w in result.warnings if "parity gap" in w.reason]
    assert flagged and flagged[0].strike == 100.0
    row = next(r for r in result.rows if r.strike == 100.0)
    assert row.parity_ok is False and row.usable is False


def test_call_put_vol_disagreement_is_flagged():
    rows = _exact_rows()
    # Raise only the call: its vol moves well away from the put's vol at the same strike.
    target = next(r for r in rows if r["strike"] == 90.0)
    target["call_bid"] = target["call_ask"] = target["call_bid"] + 0.5
    result = analyse(_chain(rows))
    assert any(w.strike == 90.0 and "disagree" in w.reason for w in result.warnings)
    row = next(r for r in result.rows if r.strike == 90.0)
    assert row.usable is False


# ---- units and missing data -----------------------------------------------------------


def test_percent_scaled_rate_is_rejected_and_named():
    with pytest.raises(ValueError, match="risk_free_rate.*percent"):
        _chain(_exact_rows(), rate=4.5)


def test_percent_scaled_dividend_is_rejected_and_named():
    with pytest.raises(ValueError, match="dividend_yield.*percent"):
        _chain(_exact_rows(), div=1.2)


def test_missing_column_is_named():
    text = "quote_date,expiry,strike,call_bid,call_ask,put_bid,put_ask,spot,risk_free_rate\n"
    with pytest.raises(ValueError, match="missing required column: dividend_yield"):
        chain_from_csv(
            io.StringIO(text + "2026-11-13T10:00:00,2026-12-18T16:00:00,100,1,1.1,1,1.1,100,0.04\n")
        )


def test_blank_market_field_is_named_not_filled():
    with pytest.raises(ValueError, match="missing required field: spot"):
        build_chain(
            _exact_rows(),
            quote_date=QUOTE,
            expiry=EXPIRY,
            spot="",
            risk_free_rate=RATE,
            dividend_yield=DIV,
        )


def test_blank_quote_is_dropped_with_warning_not_invented():
    rows = _exact_rows()
    rows[0]["call_bid"] = None
    result = analyse(_chain(rows))
    assert any(
        w.strike == rows[0]["strike"] and w.side == "call" and "missing bid or ask" in w.reason
        for w in result.warnings
    )
    assert result.rows[0].call_iv is None


def test_multiple_expiries_in_one_file_are_rejected():
    lines = [
        f"{QUOTE},{EXPIRY},100,1,1.1,1,1.1,100,0.04,0.01",
        f"{QUOTE},2027-01-15T16:00:00,100,1,1.1,1,1.1,100,0.04,0.01",
    ]
    with pytest.raises(ValueError, match="one file must hold one expiry"):
        chain_from_csv(_csv(lines))


# ---- quote rules ----------------------------------------------------------------------


def test_zero_bid_is_dropped_and_named():
    rows = _exact_rows()
    rows[2]["put_bid"] = 0.0
    result = analyse(_chain(rows))
    assert any(
        w.strike == rows[2]["strike"] and w.side == "put" and "zero bid" in w.reason
        for w in result.warnings
    )


def test_crossed_market_is_dropped_and_named():
    rows = _exact_rows()
    rows[3]["call_bid"], rows[3]["call_ask"] = 5.0, 4.0
    result = analyse(_chain(rows))
    assert any(
        w.strike == rows[3]["strike"] and "crossed market" in w.reason for w in result.warnings
    )


def test_spread_threshold_is_configurable():
    rows = _exact_rows()
    rows[5]["call_bid"], rows[5]["call_ask"] = (
        rows[5]["call_bid"] * 0.8,
        rows[5]["call_bid"] * 1.2,
    )  # 40% spread
    strict = analyse(_chain(rows))
    assert any("spread" in w.reason and w.strike == rows[5]["strike"] for w in strict.warnings)
    loose = analyse(_chain(rows), SmileConfig(max_spread_frac=0.5))
    assert not any("spread" in w.reason and w.strike == rows[5]["strike"] for w in loose.warnings)


# ---- time to expiry -------------------------------------------------------------------


def test_expired_options_are_rejected():
    with pytest.raises(ValueError, match="not after the quote time"):
        _chain(_exact_rows(), expiry="2026-11-12T16:00:00")


def test_zero_time_to_expiry_is_rejected():
    with pytest.raises(ValueError, match="not after the quote time"):
        _chain(_exact_rows(), expiry=QUOTE)


def test_very_short_expiry_warns_that_vols_are_unstable():
    quote, expiry = "2026-11-13T10:00:00", "2026-11-13T14:00:00"
    result = analyse(
        _chain(
            _exact_rows(
                t=4 / (365 * 24),
            ),
            expiry=expiry,
            quote=quote,
        )
    )
    assert any("very short expiry" in w.reason for w in result.warnings)


def test_expiry_without_time_defaults_to_1600_eastern_and_says_so():
    chain = _chain(_exact_rows(), expiry="2026-12-18")
    assert chain.expiry.hour == 16 and chain.expiry.minute == 0
    assert chain.expiry.tzinfo is not None
    assert any("16:00 US/Eastern assumed" in w.reason for w in chain.notes)


def test_quote_date_without_time_is_rejected_and_named():
    with pytest.raises(ValueError, match="quote_date needs a time"):
        _chain(_exact_rows(), quote="2026-11-13")


def test_time_to_expiry_is_minutes_over_minutes_per_year():
    result = analyse(_chain(_exact_rows()))
    minutes = (datetime.fromisoformat(EXPIRY) - datetime.fromisoformat(QUOTE)).total_seconds() / 60
    assert result.summary.t_years == pytest.approx(minutes / (365 * 24 * 60), rel=1e-12)


# ---- summary --------------------------------------------------------------------------


def test_forward_atm_and_one_sd_move():
    result = analyse(_chain(_exact_rows()))
    s = result.summary
    t = _t()
    assert s.forward == pytest.approx(SPOT * math.exp((RATE - DIV) * t), rel=1e-12)
    assert s.atm_vol == pytest.approx(_vol(s.forward), abs=1e-4)
    assert s.one_sd_move == pytest.approx(SPOT * s.atm_vol * math.sqrt(t), rel=1e-9)
    assert s.one_sd_down == pytest.approx(SPOT - s.one_sd_move)
    assert s.one_sd_up == pytest.approx(SPOT + s.one_sd_move)


def test_skew_sign_and_slope_on_a_downward_smile():
    result = analyse(_chain(_exact_rows()))
    assert result.summary.skew_vol_points > 0  # low-strike vol above high-strike vol
    assert result.summary.skew_slope < 0
    m = result.config.skew_moneyness
    f = result.summary.forward
    expected = _vol(f * math.exp(-m)) - _vol(f * math.exp(m))
    assert result.summary.skew_vol_points == pytest.approx(expected, abs=5e-4)


def test_quadratic_fit_recovers_the_quadratic_smile():
    result = analyse(_chain(_exact_rows()))
    a, b, c = result.summary.quadratic_fit
    assert a == pytest.approx(0.9, abs=2e-3)
    assert b == pytest.approx(-0.12, abs=2e-3)
    assert result.summary.quadratic_rmse < 1e-4


# ---- density --------------------------------------------------------------------------


def test_density_of_a_flat_vol_chain_is_positive_and_near_discount_mass():
    rows = _exact_rows(vol_fn=lambda k: 0.22)
    result = analyse(_chain(rows))
    assert result.summary.density_negative_share == pytest.approx(0.0, abs=1e-12)
    assert not [w for w in result.warnings if "density negative" in w.reason]
    assert result.summary.density_mass == pytest.approx(math.exp(RATE * _t()), abs=0.05)


def test_negative_density_is_flagged_with_strike():
    rows = _exact_rows(vol_fn=lambda k: 0.22)
    # A call price that is too high at one strike breaks convexity in strike there.
    rows[8]["call_bid"] = rows[8]["call_ask"] = rows[8]["call_bid"] + 3.0
    result = analyse(_chain(rows))
    flagged = [w for w in result.warnings if "density negative" in w.reason]
    assert flagged and flagged[0].strike == STRIKES[8]
    assert result.summary.density_negative_share > 0


# ---- manual entry, CSV round trip, and the command output -----------------------------


def test_manual_entry_matches_csv_path():
    manual = analyse(_chain(_exact_rows()))
    lines = []
    for r in _exact_rows():
        lines.append(
            f"{QUOTE},{EXPIRY},{r['strike']},{r['call_bid']},{r['call_ask']},{r['put_bid']},"
            f"{r['put_ask']},{SPOT},{RATE},{DIV}"
        )
    from_csv = analyse(chain_from_csv(_csv(lines)))
    assert from_csv.summary.atm_vol == pytest.approx(manual.summary.atm_vol, rel=1e-12)


def test_render_text_names_units_and_warnings():
    rows = _exact_rows()
    rows[1]["put_bid"] = 0.0
    text = render_text(analyse(_chain(rows)))
    assert "annualised decimal" in text and "Forward F" in text
    assert "strike 82.5 put: quote dropped: zero bid" in text


def test_sample_chain_runs_and_reports_its_known_warnings():
    from pathlib import Path

    sample = Path(__file__).resolve().parents[1] / "data" / "samples" / "smile_synthetic.csv"
    result = analyse(chain_from_csv(sample))
    assert result.summary.atm_vol == pytest.approx(0.22, abs=2e-3)
    reasons = " ".join(w.text() for w in result.warnings)
    assert "strike 80 put: quote dropped: zero bid" in reasons
    assert "strike 112.5 call: quote dropped: crossed market" in reasons
    assert all(
        isinstance(w, DataWarning) and (w.strike is not None or w.reason) for w in result.warnings
    )


# ---- Streamlit panel ------------------------------------------------------------------


def test_streamlit_panel_renders_with_sample_data():
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    app = Path(__file__).resolve().parents[1] / "src" / "options_platform" / "ui" / "smile_app.py"
    at = AppTest.from_file(str(app), default_timeout=60).run()
    assert not at.exception
    assert not at.error
    labels = [m.label for m in at.metric]
    assert "Forward F" in labels and "ATM vol (decimal)" in labels
    assert at.warning and "data-quality warning" in at.warning[0].value
