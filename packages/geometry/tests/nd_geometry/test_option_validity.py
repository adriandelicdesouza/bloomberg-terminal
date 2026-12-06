"""Validity flag on the option-implied density (issue #1, FLAG approach).

An invalid smile is still returned, with valid=False and the reasons. Its raw signed density is
kept, so the
clipping and normalising can be inspected rather than hidden.
"""

import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from nd_geometry import option_combine
from nd_geometry.option_combine import (
    MASS_TOLERANCE,
    _bsm_call,
    chain_from_snapshot,
    option_density,
    otm_call_quotes,
)

S, R, T, VOL = 100.0, 0.04, 0.5, 0.22
FORWARD = S * math.exp(R * T)
STRIKES = np.arange(60.0, 151.0, 5.0)
NFLX_FIXTURE = (
    Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "nflx_2026-11-13_chain.json"
)


def _chain(vol_at_strike):
    quotes = []
    for k in STRIKES:
        k = float(k)
        call = _bsm_call(S, k, T, R, vol_at_strike(k), 0.0)
        if k >= S:
            quotes.append((k, "call", call))
        else:
            quotes.append((k, "put", call - S + k * math.exp(-R * T)))
    return otm_call_quotes(quotes, S, R, T)


def _curved(c):
    return lambda k: VOL - 0.10 * math.log(k / FORWARD) + c * math.log(k / FORWARD) ** 2


def test_c0_smile_is_valid_with_no_reasons():
    strikes, calls = _chain(_curved(0.0))
    opt = option_density(strikes, calls, S, R, T)
    assert opt.valid is True
    assert opt.invalid_reasons == ()
    assert abs(opt.raw_mass - 1.0) <= MASS_TOLERANCE
    assert opt.raw_density is not None and opt.raw_density.shape == opt.grid.shape


def test_flat_vol_is_valid_and_its_density_is_unchanged():
    strikes, calls = _chain(lambda k: VOL)
    opt = option_density(strikes, calls, S, R, T)
    assert opt.valid is True
    assert opt.mean() == pytest.approx(FORWARD, rel=1e-4)


def test_c08_smile_is_flagged_invalid_with_reasons():
    strikes, calls = _chain(_curved(0.8))
    opt = option_density(strikes, calls, S, R, T)
    assert opt.valid is False
    assert any("raw mass" in r for r in opt.invalid_reasons)
    assert opt.raw_mass == pytest.approx(1.232, abs=0.01)
    # The existing warnings are kept alongside the flag.
    assert any("raw mass" in w for w in opt.warnings)
    assert any("forward" in w for w in opt.warnings)


def test_raw_values_are_kept_and_the_returned_density_is_separate():
    strikes, calls = _chain(_curved(0.8))
    opt = option_density(strikes, calls, S, R, T)
    # The unclipped, unnormalised values are kept; their integral is the reported raw mass.
    assert np.trapezoid(opt.raw_density, opt.grid) == pytest.approx(opt.raw_mass, rel=1e-6)
    # The returned density is the normalised one, and is flagged rather than presented as clean.
    assert opt.density.min() >= 0
    assert np.trapezoid(opt.density, opt.grid) == pytest.approx(1.0, rel=1e-6)


def test_returned_density_is_rebuilt_exactly_from_kept_raw_values():
    # c=0.8 has excess positive mass and no negative values, so nothing is clipped here. Its lower
    # wing holds more than the 5% cap (issue #2), so the rebuild is the clipped raw values cut back
    # to the quoted strikes
    # on that wing, then renormalised.
    strikes, calls = _chain(_curved(0.8))
    opt = option_density(strikes, calls, S, R, T)
    assert opt.clipped is False
    assert opt.capped_wings == ("lower",)
    raw = np.clip(opt.raw_density, 0.0, None)
    kept = opt.grid >= strikes.min()
    rebuilt = np.where(kept, raw, 0.0)
    rebuilt = rebuilt / np.trapezoid(rebuilt, opt.grid)
    assert np.allclose(opt.density, rebuilt)


def test_flat_smile_clipping_is_only_numerical_noise():
    strikes, calls = _chain(lambda k: VOL)
    opt = option_density(strikes, calls, S, R, T)
    assert opt.valid is True
    # Any negative grid values on a flat smile are rounding noise, and they are still reported via
    # the flag.
    assert opt.negative_mass_share < 1e-6
    if opt.clipped:
        assert np.min(opt.raw_density) > -1e-9 * np.max(np.abs(opt.raw_density))


def test_nflx_one_day_chain_reports_clipping():
    if not NFLX_FIXTURE.exists():
        pytest.skip("NFLX one-day chain fixture is not present")
    data = json.loads(NFLX_FIXTURE.read_text())
    spot, rate, t = data["spot"], data["risk_free_rate"], 1 / 365
    snap = SimpleNamespace(
        spot=spot,
        rows=[
            SimpleNamespace(strike=r[0], option_type=r[1], bid=r[2], ask=r[3]) for r in data["rows"]
        ],
    )
    strikes, calls = otm_call_quotes(chain_from_snapshot(snap, spot), spot, rate, t, 0.0)
    opt = option_density(strikes, calls, spot, rate, t, 0.0)
    assert opt.clipped is True
    assert opt.valid is False


def test_negative_share_alone_is_flagged(monkeypatch):
    # Raw mass is inside tolerance here, so only the negative-share rule can make the density
    # invalid.
    strikes, calls = _chain(lambda k: VOL)
    monkeypatch.setattr(option_combine, "NEGATIVE_SHARE_TOLERANCE", -1.0)
    opt = option_density(strikes, calls, S, R, T)
    assert abs(opt.raw_mass - 1.0) <= MASS_TOLERANCE
    assert opt.valid is False
    assert len(opt.invalid_reasons) == 1
    assert "negative mass" in opt.invalid_reasons[0]


def test_nflx_one_day_chain_is_flagged_invalid():
    if not NFLX_FIXTURE.exists():
        pytest.skip("NFLX one-day chain fixture is not present")
    data = json.loads(NFLX_FIXTURE.read_text())
    spot, rate, t = data["spot"], data["risk_free_rate"], 1 / 365
    snap = SimpleNamespace(
        spot=spot,
        rows=[
            SimpleNamespace(strike=r[0], option_type=r[1], bid=r[2], ask=r[3]) for r in data["rows"]
        ],
    )
    strikes, calls = otm_call_quotes(chain_from_snapshot(snap, spot), spot, rate, t, 0.0)
    opt = option_density(strikes, calls, spot, rate, t, 0.0)
    assert opt.valid is False
    # On this chain the defect is negative mass (about 16% of the positive part), not the raw mass
    # total.
    assert abs(opt.raw_mass - 1.0) <= MASS_TOLERANCE
    # Recomputed under the 25% spread rule (issue #4), which keeps 42 of 82 rows instead of 47 at
    # 50%.
    assert opt.negative_mass_share == pytest.approx(0.098, abs=0.005)
    assert len(opt.invalid_reasons) == 1
    assert "negative mass" in opt.invalid_reasons[0]
