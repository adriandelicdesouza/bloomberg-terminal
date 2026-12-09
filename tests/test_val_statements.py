"""Forecast statements: an unavailable valuation is passed through with its reason."""

from app.api.routers import val_statements


def test_unavailable_valuation_is_passed_through(monkeypatch):
    reason = {"status": "unavailable", "reason": "no CIK available"}
    monkeypatch.setattr(val_statements, "_bundle", lambda session, iid: reason)
    body = val_statements.ForecastIn(paths=None)
    assert val_statements.forecast_statements(1, body, session=None) == reason
