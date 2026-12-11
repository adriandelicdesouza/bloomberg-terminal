"""Every DCF number comes from erp_engine (M1 exit criterion, spec 10-milestones.md).

The engine is replaced with a spy. The valuation and the belief draws must reach the
engine and return what it returns, with no arithmetic of their own on the per-share
value. The what-if, latest and signals routes all go through ``runner.run`` or
``runner.belief``.
"""

from __future__ import annotations

from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from app.api.valuation import runner
from app.api.valuation.assumptions import derive
from tests.test_valuation_inputs import MARKET, SHARES, TODAY, _years  # noqa: E402

SENTINEL = D("123.4567")


class _Spy:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, inputs, *, trace=True):
        self.calls += 1
        per_share = SimpleNamespace(value=SENTINEL)
        return SimpleNamespace(
            per_share=per_share,
            primary=SimpleNamespace(value=D(1)),
            equity_v=SimpleNamespace(value=D(1)),
        )


@pytest.fixture
def engine(monkeypatch):
    spy = _Spy()
    monkeypatch.setattr(runner, "run_valuation", spy)
    return spy


def _assumptions():
    return derive(_years(), SHARES, MARKET, TODAY)


def test_the_valuation_returns_the_engine_per_share_unchanged(engine):
    result = runner.run(_assumptions(), TODAY, trace=False)
    assert engine.calls == 1
    assert result.per_share.value == SENTINEL


def test_belief_draws_are_all_priced_by_the_engine(engine):
    band = runner.belief(_assumptions(), TODAY, seed=1)
    assert band is not None
    assert engine.calls == runner.DRAWS
    # Every quantile is one of the engine's values: the spy returns one constant, so the
    # band collapses to it. Any arithmetic on the value would move it.
    assert band.p50 == SENTINEL
    assert band.p10 == SENTINEL and band.p90 == SENTINEL


def test_signals_take_the_engine_value_as_given():
    # The DCF signal compares the engine's fair value with the price and does not
    # recompute the value. A fair value 50% above price is LONG (gap 15%).
    gap, status = runner.dcf_signal(D("150"), D("100"))
    assert gap == D("0.5")
    assert status == "LONG"
    # 20% below price is past the -15% gap: SHORT. Within the gap is FLAT.
    assert runner.dcf_signal(D("80"), D("100"))[1] == "SHORT"
    assert runner.dcf_signal(D("105"), D("100"))[1] == "FLAT"
