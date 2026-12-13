"""Tests for FX pair instrument parsing, creation, details, quote, and GP bars."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.api.routers.instruments import InstrumentIn, _parse_fx_pair, create_instrument


def test_parse_fx_pair_variants():
    assert _parse_fx_pair("EURUSD") == ("EUR", "USD")
    assert _parse_fx_pair("eur/usd") == ("EUR", "USD")
    assert _parse_fx_pair("GBP-JPY") == ("GBP", "JPY")
    assert _parse_fx_pair("USDCAD=X") == ("USD", "CAD")
    assert _parse_fx_pair("USDUSD") is None
    assert _parse_fx_pair("AAPL") is None
    assert _parse_fx_pair("US10Y") is None


def test_create_fx_pair_rejects_identical_currencies():
    body = InstrumentIn(
        kind="fx_pair",
        display_symbol="USDUSD",
        name="Invalid",
        native_currency="USD",
        source="test",
        base_currency="USD",
        quote_currency="USD",
    )
    with pytest.raises(HTTPException) as exc:
        create_instrument(body, session=None)  # type: ignore[arg-type]
    assert exc.value.status_code == 422
    assert exc.value.detail["code"] == "bad_fx_pair"
