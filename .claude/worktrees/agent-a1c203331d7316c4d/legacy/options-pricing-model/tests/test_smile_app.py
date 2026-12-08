"""Smile Streamlit panel: density status (issue #25) and the dividend statement (issue #32).

The panel is checked through a recording stand-in for the streamlit module, so the tests need no
browser. The status logic is a plain function and is tested directly.
"""

import dataclasses
from unittest.mock import MagicMock

import pytest

from options_platform.analytics.smile import SmileConfig, analyse, chain_from_csv
from options_platform.ui import smile_app

SAMPLE = smile_app.SAMPLE


@pytest.fixture(scope="module")
def result():
    return analyse(chain_from_csv(SAMPLE), SmileConfig())


def test_density_with_negative_points_is_reported_invalid(result):
    bad = dataclasses.replace(result, density=((100.0, 0.02), (105.0, -0.001), (110.0, -0.003)))
    status, reasons = smile_app.density_status(bad)
    assert status == "invalid"
    assert len(reasons) == 1 and "2 of 3 density points are negative" in reasons[0]


def test_density_without_negative_points_is_valid(result):
    good = dataclasses.replace(result, density=((100.0, 0.02), (105.0, 0.01)))
    assert smile_app.density_status(good) == ("valid", [])


def test_missing_density_is_reported_not_computed(result):
    empty = dataclasses.replace(result, density=())
    status, reasons = smile_app.density_status(empty)
    assert status == "not computed" and reasons


def test_invalid_status_is_shown_in_the_panel_as_an_error(result, monkeypatch):
    fake = MagicMock()
    monkeypatch.setattr(smile_app, "st", fake)
    bad = dataclasses.replace(result, density=((100.0, -0.5),))
    assert smile_app.render_density_status(bad) == "invalid"
    fake.error.assert_called_once()
    message = fake.error.call_args.args[0]
    assert "INVALID" in message and "not a probability distribution" in message
    assert "1 of 1 density points are negative" in message


def test_valid_density_is_not_shown_as_invalid(result, monkeypatch):
    fake = MagicMock()
    monkeypatch.setattr(smile_app, "st", fake)
    good = dataclasses.replace(result, density=((100.0, 0.02),))
    assert smile_app.render_density_status(good) == "valid"
    fake.error.assert_not_called()
    assert "no negative points" in fake.caption.call_args.args[0]


def _panel_stub(monkeypatch):
    fake = MagicMock()
    fake.columns.side_effect = lambda n: [MagicMock() for _ in range(n)]
    monkeypatch.setattr(smile_app, "st", fake)
    return fake


def test_panel_states_where_q_came_from(result, monkeypatch):
    fake = _panel_stub(monkeypatch)
    smile_app.render_panel(result, "from the synthetic sample file")
    captions = [c.args[0] for c in fake.caption.call_args_list]
    assert any("from the synthetic sample file" in c for c in captions)
    assert not any("assumed default" in c.args[0] for c in fake.warning.call_args_list)


def test_panel_flags_an_assumed_dividend_yield(result, monkeypatch):
    fake = _panel_stub(monkeypatch)
    smile_app.render_panel(result, "typed in the manual form", q_assumed=True)
    warnings = [c.args[0] for c in fake.warning.call_args_list]
    assert any("assumed default, not a sourced yield" in w for w in warnings)


def test_manual_form_default_is_the_flagged_value():
    assert smile_app.MANUAL_DIVIDEND_DEFAULT == 0.01
