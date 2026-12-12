"""Route tests for the options chain, expiries and price routes (#214).

Each route has ok, unavailable and empty paths. The chain test builds quotes
from a synthetic SVI slice, so the recovered implied vols must match the slice.
"""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal

import pytest
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price

from tests.api.conftest import (
    add_close,
    add_contract,
    add_rate,
    add_snapshot,
    add_stock,
    add_surface,
    add_surface_input,
    clear_rates,
    needs_db,
)

pytestmark = needs_db

RATE = 0.04
DIVIDEND_YIELD = 0.01
SPOT = 100.0
PAR = f"{(math.exp(RATE) - 1) * 100:.8f}"  # percent par yield with continuous rate RATE
DAYS = 60
SVI = {"a": 0.01, "b": 0.2, "rho": -0.4, "m": 0.0, "sigma": 0.2}


def _today() -> dt.date:
    return dt.date.today()


def _svi_vol(strike: float, forward: float, t: float) -> float:
    k = math.log(strike / forward)
    w = SVI["a"] + SVI["b"] * (
        SVI["rho"] * (k - SVI["m"]) + math.sqrt((k - SVI["m"]) ** 2 + SVI["sigma"] ** 2)
    )
    return math.sqrt(w / t)


@pytest.fixture
def expiry() -> dt.date:
    return _today() + dt.timedelta(days=DAYS)


def _seed_chain(
    session_factory,
    symbol: str,
    expiry: dt.date,
    strikes=(95, 100, 105),
    bad_quote=False,
    style="European",
):
    """A stored chain on an SVI slice with rate, spot and dividend inputs."""
    now = dt.datetime.now(dt.UTC)
    t = DAYS / 365
    forward = SPOT * math.exp((RATE - DIVIDEND_YIELD) * t)
    with session_factory() as s:
        stock = add_stock(s, symbol)
        add_close(s, stock, _today() - dt.timedelta(days=1), "100")
        add_rate(s, _today() - dt.timedelta(days=1), {1: PAR, 3: PAR}, "UST_PAR")
        surface = add_surface(s, stock, now)
        surface.params = {
            "slices": [{"expiry_years": t, "params": dict(SVI), "forward": forward}]
        }
        add_surface_input(s, surface, expiry, forward=Decimal(f"{forward:.6f}"))
        for strike in strikes:
            vol = _svi_vol(strike, forward, t)
            price = bsm_price(
                SPOT, strike, t, RATE, vol, OptionType.CALL, DIVIDEND_YIELD
            )
            c = add_contract(s, stock, str(strike), "C", expiry, style=style)
            mid = Decimal(f"{price:.8f}")
            add_snapshot(
                s, stock, c, now, f"{mid - Decimal('0.01')}", f"{mid + Decimal('0.01')}"
            )
        if bad_quote:
            c = add_contract(s, stock, "110", "C", expiry)
            add_snapshot(s, stock, c, now, "1.00", "2.00")
        s.commit()
    return stock


def test_expiries_ok_lists_future_expiries(client, session_factory):
    # Only expiries in the newest chain snapshot are listed: the chain serves that one.
    expiry = _today() + dt.timedelta(days=30)
    later = _today() + dt.timedelta(days=90)
    now = dt.datetime.now(dt.UTC)
    with session_factory() as s:
        stock = add_stock(s, "EXPOK")
        c1 = add_contract(s, stock, "100", "C", expiry)
        c2 = add_contract(s, stock, "100", "P", expiry)
        c3 = add_contract(s, stock, "120", "C", later)
        add_snapshot(s, stock, c1, now, "1.00", "1.20")
        add_snapshot(s, stock, c2, now, "1.00", "1.20")
        add_snapshot(s, stock, c3, now, "2.00", "2.20")
        # Listed but not snapshotted: must not be offered, the chain cannot show it.
        add_contract(s, stock, "110", "C", _today() + dt.timedelta(days=5))
        s.commit()
    body = client.get("/api/options/EXPOK/expiries").json()
    assert body["status"] == "ok"
    assert [e["date"] for e in body["expiries"]] == [
        expiry.isoformat(),
        later.isoformat(),
    ]
    assert body["expiries"][0]["days"] == 30
    assert body["expiries"][0]["listed"] is True
    assert body["source"] == "test"


def test_expiries_empty_when_no_options_stored(client, session_factory):
    with session_factory() as s:
        add_stock(s, "EXPNONE")
        s.commit()
    body = client.get("/api/options/EXPNONE/expiries").json()
    assert body["status"] == "unavailable"
    assert body["expiries"] == []
    # No snapshot at all: the same reason the chain endpoint gives.
    assert "no chain snapshot stored" in body["reason"]


def test_expiries_unknown_security_is_unavailable(client):
    body = client.get("/api/options/NOSUCHSEC/expiries").json()
    assert body["status"] == "unavailable"
    assert body["reason"] == "unknown security NOSUCHSEC"


def test_chain_ok_recovers_svi_implied_vols(client, session_factory, expiry):
    _seed_chain(session_factory, "CHAINOK", expiry)
    r = client.get(
        f"/api/options/CHAINOK/chain?expiry={expiry.isoformat()}&side=calls&model=bs"
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["delayed"] is True
    assert body["as_of"]
    rows = {row["label"]: row for row in body["rows"]}
    assert set(rows) == {"95C", "100C", "105C"}
    forward = SPOT * math.exp((RATE - DIVIDEND_YIELD) * DAYS / 365)
    for label, strike in (("95C", 95), ("100C", 100), ("105C", 105)):
        iv = rows[label]["iv"]
        assert iv["status"] == "ok"
        expected = _svi_vol(strike, forward, DAYS / 365)
        assert float(iv["value"]) == pytest.approx(expected, abs=1e-5)
        assert rows[label]["quote_status"]["value"] == "ok"
        assert rows[label]["mid"]["status"] == "ok"
        assert rows[label]["delta"]["status"] == "ok"
        # The model is the stored fitted slice priced at the same inputs, so the
        # market mid (built from that slice) sits within the 0.01 half-spread of it.
        assert rows[label]["model"]["status"] == "ok"
        assert rows[label]["gap"]["status"] == "ok"
        assert float(rows[label]["gap"]["value"]) == pytest.approx(0.0, abs=1e-4)
    labels = [i["label"] for i in body["inputs"]]
    assert labels == [
        "Spot (stored close)",
        "Spot (parity-aligned)",
        "Forward (parity)",
        "Rate (curve to expiry)",
        "Dividends (yield, to expiry)",
        "Days",
        "Model",
    ]
    summary = {row["label"]: row["value"] for row in body["summary"]}
    assert summary["Contracts priced"] == {
        "status": "ok",
        "value": "3",
        "source": "derived from chain rows",
        "as_of": None,
        "flags": [],
    }
    assert summary["Median |gap|"]["status"] == "ok"
    inputs = {i["label"]: i["value"] for i in body["inputs"]}
    assert float(inputs["Rate (curve to expiry)"]["value"]) == pytest.approx(RATE)
    assert float(inputs["Dividends (yield, to expiry)"]["value"]) == pytest.approx(
        DIVIDEND_YIELD, abs=1e-6
    )
    assert inputs["Model"]["status"] == "ok"


def test_chain_american_crr_greeks_are_computed(client, session_factory, expiry):
    _seed_chain(session_factory, "CHAINAM", expiry, style="American")
    body = client.get(
        f"/api/options/CHAINAM/chain?expiry={expiry.isoformat()}&side=calls&model=crr"
    ).json()
    row = next(r for r in body["rows"] if r["label"] == "100C")
    for k in ("delta", "gamma", "theta", "vega"):
        assert row[k]["status"] == "ok", row[k]
    assert 0.3 < float(row["delta"]["value"]) < 0.7
    assert float(row["gamma"]["value"]) > 0
    assert float(row["theta"]["value"]) < 0
    assert float(row["vega"]["value"]) > 0
    assert "CRR" in row["delta"]["source"]


def test_chain_rejected_quote_keeps_row_with_reason(client, session_factory, expiry):
    _seed_chain(session_factory, "CHAINREJ", expiry, bad_quote=True)
    body = client.get(
        f"/api/options/CHAINREJ/chain?expiry={expiry.isoformat()}&side=calls"
    ).json()
    rows = {row["label"]: row for row in body["rows"]}
    rejected = rows["110C"]
    assert rejected["quote_status"]["status"] == "ok"
    assert rejected["quote_status"]["value"].startswith("rejected: spread")
    assert "D34" in rejected["quote_status"]["value"]
    assert float(rejected["mid"]["value"]) == pytest.approx(1.5)
    assert rejected["iv"]["status"] == "unavailable"
    assert rejected["iv"]["reason"].startswith("not identified")
    summary = {row["label"]: row["value"] for row in body["summary"]}
    assert summary["Quotes rejected"]["value"] == "1"


def test_chain_without_any_snapshot_cites_missing_source(
    client, session_factory, expiry
):
    with session_factory() as s:
        add_stock(s, "CHAINNONE")
        s.commit()
    body = client.get(
        f"/api/options/CHAINNONE/chain?expiry={expiry.isoformat()}"
    ).json()
    assert body["status"] == "unavailable"
    assert body["rows"] == []
    assert "No approved option-chain source (#74)" in body["reason"]


def test_chain_empty_for_expiry_without_snapshot(client, session_factory, expiry):
    _seed_chain(session_factory, "CHAINEMPTY", expiry)
    other = expiry + dt.timedelta(days=30)
    body = client.get(
        f"/api/options/CHAINEMPTY/chain?expiry={other.isoformat()}"
    ).json()
    assert body["status"] == "unavailable"
    assert body["rows"] == []
    assert f"no chain snapshot stored for {other.isoformat()}" in body["reason"]


def test_chain_without_rate_curve_leaves_iv_unavailable(
    client, session_factory, expiry
):
    now = dt.datetime.now(dt.UTC)
    with session_factory() as s:
        clear_rates(s, "UST_PAR")
        stock = add_stock(s, "CHAINNORATE")
        add_close(s, stock, _today() - dt.timedelta(days=1), "100")
        surface = add_surface(s, stock, now)
        add_surface_input(s, surface, expiry)
        c = add_contract(s, stock, "100", "C", expiry)
        add_snapshot(s, stock, c, now, "5.00", "5.10")
        s.commit()
    body = client.get(
        f"/api/options/CHAINNORATE/chain?expiry={expiry.isoformat()}"
    ).json()
    assert body["status"] == "ok"
    row = body["rows"][0]
    assert row["mid"]["status"] == "ok"
    assert row["iv"]["status"] == "unavailable"
    assert "rate curve" in row["iv"]["reason"]
    rate_input = next(i for i in body["inputs"] if i["label"].startswith("Rate"))
    assert rate_input["value"]["status"] == "unavailable"


def test_chain_rejects_unknown_side(client, expiry):
    r = client.get(f"/api/options/ANY/chain?expiry={expiry.isoformat()}&side=sideways")
    assert r.status_code == 422


def test_price_bs_matches_closed_form(client):
    body = client.post(
        "/api/options/price",
        json={
            "type": "call",
            "model": "bs",
            "spot": "100",
            "strike": "100",
            "days": 365,
            "vol": "0.2",
            "rate": "0.05",
            "div_yield": "0.01",
        },
    ).json()
    assert body["status"] == "ok"
    expected = bsm_price(100, 100, 1.0, 0.05, 0.2, OptionType.CALL, 0.01)
    assert float(body["price"]["value"]) == pytest.approx(expected, abs=1e-8)
    assert body["price"]["status"] == "ok"
    assert body["delta"]["status"] == "ok"
    assert body["rho"]["status"] == "ok"


def test_price_crr_put_is_american_and_greeks_are_computed(client):
    euro = client.post(
        "/api/options/price",
        json={
            "type": "put",
            "model": "bs",
            "spot": "100",
            "strike": "120",
            "days": 365,
            "vol": "0.3",
            "rate": "0.05",
        },
    ).json()
    amer = client.post(
        "/api/options/price",
        json={
            "type": "put",
            "model": "crr",
            "spot": "100",
            "strike": "120",
            "days": 365,
            "vol": "0.3",
            "rate": "0.05",
        },
    ).json()
    assert amer["price"]["status"] == "ok"
    assert float(amer["price"]["value"]) >= float(euro["price"]["value"]) - 1e-6
    for k in ("delta", "gamma", "theta", "vega", "rho"):
        assert amer[k]["status"] == "ok"
    assert float(amer["delta"]["value"]) < 0


def test_price_discrete_dividends_lower_the_call(client):
    base = {
        "type": "call",
        "model": "bs",
        "spot": "100",
        "strike": "100",
        "days": 180,
        "vol": "0.25",
        "rate": "0.04",
    }
    none = client.post("/api/options/price", json=base).json()
    with_div = client.post(
        "/api/options/price",
        json={**base, "dividends": [{"days": 90, "amount": "2.00"}]},
    ).json()
    assert float(with_div["price"]["value"]) < float(none["price"]["value"])
    assert with_div["price"]["status"] == "ok"


def test_price_rejects_json_numbers_and_double_dividend_forms(client):
    bad_number = client.post(
        "/api/options/price",
        json={
            "type": "call",
            "spot": 100,
            "strike": "100",
            "days": 30,
            "vol": "0.2",
            "rate": "0.04",
        },
    )
    assert bad_number.status_code == 422
    both = client.post(
        "/api/options/price",
        json={
            "type": "call",
            "spot": "100",
            "strike": "100",
            "days": 30,
            "vol": "0.2",
            "rate": "0.04",
            "dividends": [{"days": 10, "amount": "1"}],
            "div_yield": "0.01",
        },
    )
    assert both.status_code == 422


def test_price_invalid_vol_is_422_not_a_value(client):
    r = client.post(
        "/api/options/price",
        json={
            "type": "call",
            "spot": "100",
            "strike": "100",
            "days": 30,
            "vol": "0",
            "rate": "0.04",
        },
    )
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "invalid_input"
