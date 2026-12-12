"""#599: USD trade FX and value, and the summary's holdings/cash composition."""

from datetime import date
from decimal import Decimal as D
from types import SimpleNamespace

from app.api.routers.pf_views import _holdings_usd
from app.api.routers.trades import _trade_json


def trade(**kw):
    base = {
        "id": 1,
        "instrument_id": 1,
        "side": "buy",
        "quantity": D("10"),
        "price": D("12.5"),
        "fees": D("1"),
        "currency": "USD",
        "trade_date": date(2026, 12, 4),
        "settle_date": None,
        "fx_to_usd": None,
        "fx_source": None,
        "note": None,
    }
    base.update(kw)
    return SimpleNamespace(**base)


def test_usd_trade_has_fx_one_and_value():
    out = _trade_json(trade(), "MAIN", "AAPL")
    assert out["fx_to_usd"] == "1.00"
    assert D(out["value_usd"]) == D("125")


def test_option_value_uses_multiplier():
    out = _trade_json(trade(quantity=D("2"), price=D("1.5")), "MAIN", multiplier=D(100))
    assert D(out["value_usd"]) == D("300")


def test_non_usd_value_uses_stored_fx_and_missing_fx_is_unavailable():
    cad = _trade_json(trade(currency="CAD", fx_to_usd=D("0.75")), "MAIN")
    assert cad["fx_to_usd"] == "0.75"
    assert D(cad["value_usd"]) == D("93.75")
    assert _trade_json(trade(currency="CAD"), "MAIN")["value_usd"] is None


def test_holdings_sum_and_unavailable_position():
    ok = [{"market_value_usd": "100.50"}, {"market_value_usd": "-20.00"}]
    assert _holdings_usd(ok) == D("80.50")
    assert _holdings_usd([*ok, {"market_value_usd": {"status": "unavailable"}}]) is None
