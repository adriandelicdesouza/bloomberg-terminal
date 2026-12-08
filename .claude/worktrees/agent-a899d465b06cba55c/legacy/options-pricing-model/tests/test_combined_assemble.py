"""_assemble passes the option density's valid flag and invalid reasons to the payload (issue #24).

The analysis is a stub; the option density and the combination are the real nd_geometry objects.
"""

import math
from datetime import date
from types import SimpleNamespace

import numpy as np

from nd_geometry.option_combine import _bsm_call, combine, option_density, otm_call_quotes
from options_platform import combined

S, R, T = 100.0, 0.04, 0.5
FORWARD = S * math.exp(R * T)
STRIKES = np.arange(60.0, 151.0, 5.0)


def _option(vol_at_strike):
    quotes = []
    for k in STRIKES:
        k = float(k)
        call = _bsm_call(S, k, T, R, vol_at_strike(k), 0.0)
        if k >= S:
            quotes.append((k, "call", call))
        else:
            quotes.append((k, "put", call - S + k * math.exp(-R * T)))
    strikes, calls = otm_call_quotes(quotes, S, R, T)
    return option_density(strikes, calls, S, R, T)


def _flat(k):
    return 0.22


def _strongly_curved(k):
    # Same shape as the flagged case in tests/test_nd_option_density.py (issue #1, c = 0.8).
    x = math.log(k / FORWARD)
    return 0.22 - 0.10 * x + 0.8 * x * x


def _stub_analysis():
    model = SimpleNamespace(base_case=lambda: {}, evaluate=lambda inputs: {"implied_price": 100.0})
    reverse = SimpleNamespace(implied={}, prob_at_or_above=0.5)
    return SimpleNamespace(model=model, reverse=reverse, hull=None, story=None)


def _assemble(opt):
    dcf = np.linspace(80.0, 120.0, 400)
    combo = combine(dcf, opt, S)
    snap = SimpleNamespace(expiry=date(2026, 12, 18))
    return combined._assemble(
        "TEST",
        snap,
        T,
        S,
        R,
        (0.0, "assumed 0: test", True),
        _stub_analysis(),
        opt,
        combo,
        dcf,
    )


def test_a_usable_smile_arrives_with_valid_true_and_no_reasons():
    payload = _assemble(_option(_flat))
    assert payload["option"]["valid"] is True
    assert payload["option"]["invalid_reasons"] == []
    assert not any("INVALID" in line for line in payload["explanations"])


def test_an_invalid_smile_arrives_with_valid_false_and_its_reasons():
    opt = _option(_strongly_curved)
    assert opt.valid is False and opt.invalid_reasons  # the precondition this test relies on
    payload = _assemble(opt)
    assert payload["option"]["valid"] is False
    assert payload["option"]["invalid_reasons"] == list(opt.invalid_reasons)
    assert any("INVALID" in line for line in payload["explanations"])
    assert payload["option"]["raw_mass"] == opt.raw_mass
