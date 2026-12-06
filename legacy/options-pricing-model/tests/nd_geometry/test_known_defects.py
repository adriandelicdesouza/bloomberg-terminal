"""Known defects, written against their correct expected results and marked strict xfail.

strict=True: when a fix makes the test pass, pytest reports XPASS as a failure, so the marker must
be removed
in the same change that fixes the defect.
"""

import json
import math
from pathlib import Path

import numpy as np
import pytest

from nd_geometry.backtest import backtest_company
from nd_geometry.option_combine import (
    MASS_TOLERANCE,
    _bsm_call,
    option_density,
    otm_call_quotes,
)

S, R, T, VOL = 100.0, 0.04, 0.5, 0.22
FORWARD = S * math.exp(R * T)
STRIKES = np.arange(60.0, 151.0, 5.0)
FACTS = (
    Path(__file__).resolve().parents[2] / ".cache" / "33f715f3ea6d35be66e091c52e3b6cc76d712394.bin"
)


def _curved_chain(c):
    """Calls and puts quoted from the smile vol(K) = VOL - 0.10 ln(K/F) + c ln(K/F)^2, as in the
    assessment (E.3)."""
    quotes = []
    for k in STRIKES:
        k = float(k)
        x = math.log(k / FORWARD)
        call = _bsm_call(S, k, T, R, VOL - 0.10 * x + c * x * x, 0.0)
        if k >= S:
            quotes.append((k, "call", call))
        else:
            quotes.append((k, "put", call - S + k * math.exp(-R * T)))
    return otm_call_quotes(quotes, S, R, T)


def test_invalid_smile_is_refused_or_flagged():
    # Issue #1 (assessment E.3). The FLAG approach: a smile with c=0.8 (raw mass 1.23, mean 8% below
    # the forward)
    # is returned with valid=False and the reasons, not as a clean density.
    strikes, calls = _curved_chain(0.8)
    try:
        opt = option_density(strikes, calls, S, R, T)
    except ValueError:
        return  # refusing an invalid smile is also correct
    assert not opt.valid
    assert opt.invalid_reasons
    assert abs(opt.raw_mass - 1.0) > MASS_TOLERANCE


@pytest.mark.xfail(
    strict=True,
    reason="Issue #8 (assessment J): on the committed NFLX facts the 80% DCF band holds 44% of "
    "outcomes, "
    "against a target of 80%.",
)
def test_nflx_80_percent_band_is_calibrated():
    if not FACTS.exists():
        pytest.skip("NFLX facts fixture is not present")
    raw = json.loads(FACTS.read_bytes())
    result = backtest_company(raw, "NFLX", draws=1000)
    assert result.coverage(0.8) == pytest.approx(0.80, abs=0.10)
