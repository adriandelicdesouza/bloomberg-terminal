import sys
import types

import pytest

from backend import main


def mock_dcf_data():
    years = [str(year) for year in range(2016, 2026)]

    # Revenue deliberately increases by a different amount each year.
    revenue = {
        year: (i + 1) * 1000
        for i, year in enumerate(years)
    }

    # Each metric has a deliberately distinct value by year so that
    # selecting the wrong historical period produces a different average.
    ebit = {
        year: revenue[year] * ((10 + i) / 100)
        for i, year in enumerate(years)
    }

    da = {
        year: revenue[year] * ((2 + i) / 100)
        for i, year in enumerate(years)
    }

    capex = {
        year: revenue[year] * ((3 + i) / 100)
        for i, year in enumerate(years)
    }

    pretax = {
        year: revenue[year] * 0.8
        for year in years
    }

    tax = {
        year: pretax[year] * ((15 + i) / 100)
        for i, year in enumerate(years)
    }

    return {
        "revenue": revenue,
        "ebit": ebit,
        "da": da,
        "capex": capex,
        "pretax": pretax,
        "tax": tax,
    }


class FakeTicker:
    def __init__(self, ticker):
        self.info = {
            "longName": "Test Company",
            "totalDebt": 0,
            "totalCash": 0,
            "sharesOutstanding": 1_000_000,
            "currentPrice": 100,
            "beta": 1.0,
            "currency": "USD",
        }


def mock_yfinance(monkeypatch):
    fake_yfinance = types.ModuleType("yfinance")
    fake_yfinance.Ticker = FakeTicker

    monkeypatch.setitem(
        sys.modules,
        "yfinance",
        fake_yfinance,
    )


@pytest.fixture
def dcf_result(monkeypatch):
    monkeypatch.setattr(
        main,
        "fetch_sec_historicals",
        lambda ticker: mock_dcf_data(),
    )

    monkeypatch.setattr(
        main,
        "fetch_fred_series",
        lambda series, limit=1: [{"value": 4.5}],
    )

    mock_yfinance(monkeypatch)

    return main.fetch_dcf_historicals("TEST")


def test_frontend_rows_remain_newest_first(dcf_result):
    years = [row["year"] for row in dcf_result["rows"]]

    assert years == [
        "2025",
        "2024",
        "2023",
        "2022",
        "2021",
        "2020",
        "2019",
        "2018",
        "2017",
        "2016",
    ]


def test_recent_5_year_revenue_growth_uses_latest_five(dcf_result):
    assumptions = dcf_result["defaults"]["rev_growth_1_5"]

    expected = pytest.approx(
        (20.0 + 16.7 + 14.3 + 12.5 + 11.1) / 5,
        rel=1e-6,
    )

    assert assumptions["avg"] == expected


def test_recent_3_year_revenue_growth_uses_latest_three(dcf_result):
    assumptions = dcf_result["defaults"]["rev_growth_1_5"]

    expected = pytest.approx(
        (14.3 + 12.5 + 11.1) / 3,
        rel=1e-6,
    )

    assert assumptions["3y"] == expected


def test_older_5_year_window_unavailable_with_ten_revenue_years(dcf_result):
    # Ten revenue years give nine growth rates: not enough for a five-rate older window.
    # The years 6-10 assumption fades halfway from the years 1-5 rate toward terminal growth.
    from backend import valuation_defaults as vd

    defaults = dcf_result["defaults"]
    assert defaults["history_older_5yr_avg"] is None
    g1 = defaults["rev_growth_1_5"]["avg"]
    assert defaults["terminal_growth"] == vd.TERMINAL_GROWTH
    assert defaults["rev_growth_6_10"]["avg"] == pytest.approx(round((g1 + vd.TERMINAL_GROWTH) / 2, 2))


def test_older_5_year_window_uses_five_rates_with_eleven_years(monkeypatch):
    data = mock_dcf_data()
    for key in data:
        data[key] = {str(int(y) + 1): v for y, v in data[key].items()}
    data["revenue"]["2016"] = 500  # 11 years: 2016..2026
    for key in ("ebit", "da", "capex", "pretax", "tax"):
        data[key]["2016"] = None
    monkeypatch.setattr(main, "fetch_sec_historicals", lambda ticker: data)
    monkeypatch.setattr(main, "fetch_fred_series", lambda series, limit=1: [{"value": 4.5}])
    mock_yfinance(monkeypatch)
    result = main.fetch_dcf_historicals("TEST11")
    # Revenues 500, 1000, 2000, ... 10000: rates 6-10 years back are 100, 100, 50, 33.3, 25.
    expected = (100.0 + 100.0 + 50.0 + 100 / 3 + 25.0) / 5
    assert result["defaults"]["history_older_5yr_avg"] == pytest.approx(expected, rel=1e-6)


@pytest.mark.parametrize(
    "key,expected",
    [
        ("ebit_margin", (17 + 18 + 19) / 3),
        ("da_pct", (9 + 10 + 11) / 3),
        ("capex_pct", (10 + 11 + 12) / 3),
        ("tax_rate", (22 + 23 + 24) / 3),
    ],
)
def test_recent_3_year_operating_assumptions_use_latest_three(
    dcf_result,
    key,
    expected,
):
    assert dcf_result["defaults"][key]["3y"] == pytest.approx(expected)


def test_missing_historical_values_do_not_break_period_calculations(
    monkeypatch,
):
    data = mock_dcf_data()

    # Remove one recent value from each metric.
    data["ebit"]["2025"] = None
    data["da"]["2024"] = None
    data["capex"]["2023"] = None
    data["tax"]["2025"] = None

    monkeypatch.setattr(
        main,
        "fetch_sec_historicals",
        lambda ticker: data,
    )

    monkeypatch.setattr(
        main,
        "fetch_fred_series",
        lambda series, limit=1: [{"value": 4.5}],
    )

    mock_yfinance(monkeypatch)

    result = main.fetch_dcf_historicals("TEST")

    assert result["defaults"]["ebit_margin"]["3y"] is not None
    assert result["defaults"]["da_pct"]["3y"] is not None
    assert result["defaults"]["capex_pct"]["3y"] is not None
    assert result["defaults"]["tax_rate"]["3y"] is not None


def test_cagr_positive_growth():
    values = [
        100_000_000,
        118_920_712,
        141_421_356,
        168_179_283,
        200_000_000,
    ]

    assert main.calculate_cagr(values, periods=4) == pytest.approx(
        18.9,
        abs=0.1,
    )


def test_cagr_declining_revenue():
    values = [
        200_000_000,
        168_179_283,
        141_421_356,
        118_920_712,
        100_000_000,
    ]

    assert main.calculate_cagr(values, periods=4) == pytest.approx(
        -15.9,
        abs=0.1,
    )


def test_cagr_flat_revenue():
    values = [
        100_000_000,
        100_000_000,
        100_000_000,
        100_000_000,
        100_000_000,
    ]

    assert main.calculate_cagr(values, periods=4) == pytest.approx(0.0)


def test_cagr_missing_values():
    values = [
        100_000_000,
        None,
        150_000_000,
        None,
        200_000_000,
    ]

    result = main.calculate_cagr(values)

    assert result is not None
    assert result == pytest.approx(18.9, abs=0.1)


def test_cagr_requires_two_valid_observations():
    values = [
        None,
        100_000_000,
        None,
    ]

    assert main.calculate_cagr(values) is None


def test_cagr_is_based_on_chronological_observations():
    chronological = [
        100_000_000,
        118_920_712,
        141_421_356,
        168_179_283,
        200_000_000,
    ]

    assert main.calculate_cagr(chronological, periods=4) == pytest.approx(
        18.9,
        abs=0.1,
    )


def test_cagr_does_not_depend_on_frontend_row_order(dcf_result):
    assumptions = dcf_result["defaults"]["rev_growth_1_5"]

    # SEC revenue is sorted chronologically before CAGR calculation.
    # The frontend rows are independently returned newest first.
    assert assumptions["cagr"] > 0

def test_cagr_trailing_missing_value_uses_valid_span():
    assert main.calculate_cagr([100, 121, None]) == pytest.approx(21.0, rel=1e-9)


def test_cagr_leading_missing_value_uses_valid_span():
    assert main.calculate_cagr([None, 100, 121]) == pytest.approx(21.0, rel=1e-9)
