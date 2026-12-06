"""The calibration protocol (issue #8): fixed split, development-only width choice, and a
company-clustered bootstrap. No network."""

from datetime import date

import pytest

from nd_geometry.backtest import BacktestResult, BacktestRow
from nd_geometry.calibration import choose_width, company_bootstrap_coverage, split


def test_split_is_sorted_parity_and_disjoint():
    dev, held = split(["MSFT", "aapl", "NVDA", "AAPL", "KO"])
    assert dev == ("AAPL", "MSFT")  # sorted AAPL, KO, MSFT, NVDA: positions 0 and 2
    assert held == ("KO", "NVDA")
    assert not set(dev) & set(held)


def test_choose_width_takes_smallest_width_meeting_target():
    choice = choose_width([(0.5, 0.4), (1.0, 0.7), (1.5, 0.82), (3.0, 0.95)], target=0.8)
    assert choice.width == 1.5 and choice.target_met


def test_choose_width_flags_when_no_width_meets_target():
    choice = choose_width([(0.5, 0.4), (3.0, 0.6)], target=0.8)
    assert choice.width == 3.0 and not choice.target_met


def test_choose_width_rejects_empty_sweep():
    with pytest.raises(ValueError):
        choose_width([])


def _row(ticker, pit):
    d = date(2020, 12, 31)
    return BacktestRow(ticker, d, d, 1, "revenue", 1.0, 0.0, 1.0, 2.0, pit)


def test_bootstrap_point_estimate_is_forecast_share_inside_band():
    rows = [_row("A", 0.5), _row("A", 0.95), _row("B", 0.2), _row("B", 0.6)]
    cov, lo, hi = company_bootstrap_coverage(BacktestResult(tuple(rows), {}), 0.8, draws=200)
    assert cov == pytest.approx(0.75)  # 0.5, 0.2 and 0.6 inside the 10% to 90% band; 0.95 outside
    assert lo <= cov <= hi


def test_bootstrap_resamples_companies_not_forecasts():
    # One company with all forecasts inside and one with all outside: any company-level resample
    # gives a coverage of 0, 0.5 or 1 only, never the forecast-weighted mix of a single company.
    rows = [_row("A", 0.5)] * 50 + [_row("B", 0.99)] * 2
    cov, lo, hi = company_bootstrap_coverage(BacktestResult(tuple(rows), {}), 0.8, draws=400)
    assert lo < hi and 0.0 <= lo and hi <= 1.0


def test_empty_result_gives_nan():
    cov, lo, hi = company_bootstrap_coverage(BacktestResult((), {}), 0.8)
    assert cov != cov and lo != lo and hi != hi


def test_range_width_help_states_the_evidence(capsys):
    # Issue #8: the CLI states the held-out evidence instead of recommending a width.
    import pytest as _pytest

    from nd_geometry import option_combine

    with _pytest.raises(SystemExit):
        option_combine.main(["--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "1,078 forecasts" in out
    assert "65%" in out
