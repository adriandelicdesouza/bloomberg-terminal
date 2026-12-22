"""Guards on the Gordon-form terminal value: a non-positive discount rate is refused."""

from __future__ import annotations

from decimal import Decimal

import pytest

from erp_engine.core.errors import EngineError
from erp_engine.core.timeline import Convention
from erp_engine.core.validation import ValidationReport
from erp_engine.dcf.terminal import terminal_value
from erp_engine.inputs import ExitMetric, Terminal, TerminalForm

D = Decimal


def _tv(rate: D, form: TerminalForm = TerminalForm.SIMPLE, g: D | None = None):
    return terminal_value(
        Terminal(form=form, g=D("0.02") if g is None else g),
        final_flow=D(100),
        final_income=D(150),
        final_metric={ExitMetric.EBITDA: D(200)},
        rate=rate,
        end_time=D(5),
        convention=Convention.END_OF_PERIOD,
        is_equity=False,
        run_lease_basis=None,
        risk_free_rate=None,
        report=ValidationReport(),
    )


@pytest.mark.parametrize("rate", [D(0), D("-0.01")])
def test_non_positive_rate_refused_for_gordon(rate: D) -> None:
    with pytest.raises(EngineError) as exc:
        _tv(rate)
    assert exc.value.code == "discount_rate_non_positive"


def test_positive_rate_still_values() -> None:
    res = _tv(D("0.08"))
    assert res.value == D(100) * D("1.02") / D("0.06")


def test_exit_multiple_not_affected_by_rate_guard_on_rate() -> None:
    spec = Terminal(form=TerminalForm.EXIT_MULTIPLE, g=D(0), exit_multiple=D(10))
    res = terminal_value(
        spec,
        final_flow=D(100),
        final_income=D(150),
        final_metric={ExitMetric.EBITDA: D(200)},
        rate=D(0),
        end_time=D(5),
        convention=Convention.END_OF_PERIOD,
        is_equity=False,
        run_lease_basis=None,
        risk_free_rate=None,
        report=ValidationReport(),
    )
    assert res.value == D(2000)
