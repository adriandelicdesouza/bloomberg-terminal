"""Saved DCF scenarios: an unavailable run is refused, so a scenario never holds a value
the engine did not produce. The database path is covered by the migrations job."""

import pytest
from fastapi import HTTPException

from app.api.routers import val_scenarios


def test_unavailable_fair_value_is_refused(monkeypatch):
    def fake_whatif(instrument_id, body, session):
        return {
            "wacc": {"status": "ok", "value": "8.0000", "source": "x", "as_of": "t"},
            "fair_value": {
                "status": "unavailable",
                "reason": "engine refused the inputs: g >= r",
            },
            "enterprise_value": {"status": "unavailable", "reason": "x"},
            "rows": [],
            "as_of": "t",
        }

    monkeypatch.setattr(val_scenarios, "whatif", fake_whatif)
    with pytest.raises(HTTPException) as err:
        val_scenarios._run(None, 1, {"growth": "0.05"})
    assert err.value.status_code == 422
    assert err.value.detail["code"] == "not_saved"


def test_ok_run_is_stored_as_plain_json(monkeypatch):
    def fake_whatif(instrument_id, body, session):
        return {
            "wacc": {"status": "ok", "value": "8.0000", "source": "x", "as_of": "t"},
            "fair_value": {
                "status": "ok",
                "value": "123.4500",
                "source": "x",
                "as_of": "t",
            },
            "enterprise_value": {
                "status": "ok",
                "value": "1000.0000",
                "source": "x",
                "as_of": "t",
            },
            "rows": [],
            "as_of": "t",
        }

    monkeypatch.setattr(val_scenarios, "whatif", fake_whatif)
    out = val_scenarios._run(None, 1, {"growth": "0.05"})
    assert out["fair_value"]["value"] == "123.4500"  # strings are kept exactly


def test_driver_ratio_is_null_when_a_year_is_missing():
    from decimal import Decimal as D

    assert val_scenarios._ratio(None, D(100)) is None
    assert val_scenarios._ratio(D(10), D(0)) is None
    assert val_scenarios._ratio(D(25), D(100)) == D("0.25")
