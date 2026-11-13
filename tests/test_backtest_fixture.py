"""Issue #8: the backtest on the committed NFLX facts reproduces the coverage the issue reports.

The facts file is read by its cache key. It is a local, git-tracked copy; the test is skipped if it
is absent.
"""

from pathlib import Path

import pytest

from nd_geometry.backtest import backtest_company

FACTS = (
    Path(__file__).resolve().parents[1] / ".cache" / "33f715f3ea6d35be66e091c52e3b6cc76d712394.bin"
)


@pytest.fixture(scope="module")
def nflx_result():
    if not FACTS.exists():
        pytest.skip("NFLX facts fixture is not present")
    import json

    raw = json.loads(FACTS.read_bytes())
    return backtest_company(raw, "NFLX", draws=1000)


def test_forecast_count_and_origins(nflx_result):
    assert len(nflx_result.rows) == 105
    assert len({r.origin for r in nflx_result.rows}) == 13


def test_central_80_band_is_under_covered(nflx_result):
    # The issue's figure is 44% against a target of 80%: the bands are too narrow for this company.
    assert nflx_result.coverage(0.8) == pytest.approx(0.438, abs=0.01)


def test_central_50_band_and_mean_pit(nflx_result):
    assert nflx_result.coverage(0.5) == pytest.approx(0.248, abs=0.01)
    assert nflx_result.mean_pit() == pytest.approx(0.68, abs=0.02)
