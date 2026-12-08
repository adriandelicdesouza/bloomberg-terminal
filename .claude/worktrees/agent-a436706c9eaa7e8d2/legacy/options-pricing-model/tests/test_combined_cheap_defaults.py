"""Cheaper defaults for the combined view (issue #17).

The cold combined run took about 34 s, almost all of it in the support-point search
(nd_geometry.support), which scales with the number of directions. The defaults now use
DEFAULT_DIRECTIONS = 100 for the two belief densities and keep HULL_DIRECTIONS = 200 for the hull
report. Measured on the committed NFLX facts, the DCF quantiles, the probability and the feasible
price interval did not move between 300 and 100 directions. The stated tolerance below
is the bound this test enforces; docs/METHODOLOGY.md records the measurement.
"""

import inspect
import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from nd_geometry.correlation import default_dcf_correlation
from nd_geometry.dcf import company_model
from nd_geometry.density import belief_density
from nd_geometry.filings import company_from_facts
from nd_geometry.reverse import reverse_dcf
from options_platform import combined

FACTS = (
    Path(__file__).resolve().parents[1] / ".cache" / "33f715f3ea6d35be66e091c52e3b6cc76d712394.bin"
)

# Stated tolerance of the cheaper default (100 directions) against the previous default (300
# directions).
REL_TOL_PRICE = 0.01  # DCF quantiles and feasible-interval ends, relative to the old value
ABS_TOL_PROB = 0.01  # probability of at-or-above-market, absolute


def test_cheaper_defaults_are_declared():
    assert combined.DEFAULT_DIRECTIONS == 100
    assert combined.HULL_DIRECTIONS == 200
    sig = inspect.signature(combined.combined_payload)
    assert sig.parameters["directions"].default == combined.DEFAULT_DIRECTIONS
    assert combined.DEFAULT_DIRECTIONS < 300  # the nd_geometry default this replaces


def test_combined_payload_passes_directions_to_the_analysis(monkeypatch):
    seen = {}
    spot_snap = SimpleNamespace(
        spot=63.4,
        expiry=date.today() + timedelta(days=30),
        risk_free_rate=0.04,
        dividend_yield=None,
        dividend_source=None,
        ticker="NFLX",
    )

    class FakeAdapter:
        def fetch(self, ticker, expiry=None):
            return spot_snap

    class Stop(Exception):
        pass

    def fake_analyse(ticker, **kwargs):
        seen.update(kwargs)
        raise Stop

    monkeypatch.setattr(combined, "YFinanceAdapter", FakeAdapter)
    monkeypatch.setattr(combined, "analyse_company", fake_analyse)
    with pytest.raises(Stop):
        combined.combined_payload("NFLX")
    assert seen["directions"] == combined.DEFAULT_DIRECTIONS
    assert seen["hull_directions"] == combined.HULL_DIRECTIONS

    with pytest.raises(Stop):
        combined.combined_payload("NFLX", directions=250)
    assert seen["directions"] == 250


def test_cheaper_default_is_within_stated_tolerance_on_nflx_facts():
    if not FACTS.exists():
        pytest.skip("NFLX facts fixture is not present")
    raw = json.loads(FACTS.read_bytes())
    company = company_from_facts(raw, ticker="NFLX", cik=0, range_width=1.0)
    model, _ = company_model(company, None, 5, wacc_build=True, per_year=True)
    corr = default_dcf_correlation(model.input_names)
    old = belief_density(model, draws=500, seed=0, correlation=corr, directions=300)
    new = belief_density(
        model, draws=500, seed=0, correlation=corr, directions=combined.DEFAULT_DIRECTIONS
    )

    prices_old = np.percentile(old.column("implied_price"), [5, 25, 50, 75, 95])
    prices_new = np.percentile(new.column("implied_price"), [5, 25, 50, 75, 95])
    assert np.all(np.abs(prices_new - prices_old) <= REL_TOL_PRICE * np.abs(prices_old))

    idx = model.output_names.index("implied_price")
    for old_end, new_end in zip(
        old.feasible.bounds()[idx], new.feasible.bounds()[idx], strict=True
    ):
        assert abs(new_end - old_end) <= REL_TOL_PRICE * abs(old_end)

    market = 63.404998779296875  # NFLX spot in the committed facts snapshot
    p_old = reverse_dcf(old, market).prob_at_or_above
    p_new = reverse_dcf(new, market).prob_at_or_above
    assert abs(p_new - p_old) <= ABS_TOL_PROB
