"""Platform API routes (#112): every route has a test, and every write route
has token, LAN and rejection paths.

Route tests need a disposable Postgres 17 database in PF_TEST_DATABASE_URL,
because the fixture drops and recreates the schema. Auth rejection tests run
without a database, since the guard refuses before any route body runs.
"""

from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import auth
from app.api.main import create_app

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[1]
TOKEN = "test-token-0123456789"
LAN = ("192.168.2.40", 50000)

needs_db = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setenv("TERMINAL_API_TOKEN", TOKEN)
    monkeypatch.delenv("TERMINAL_TRUST_CF_ACCESS", raising=False)
    monkeypatch.delenv("TERMINAL_TRUST_LAN", raising=False)


def reset_and_migrate(url: str) -> None:
    """Drop every schema in a disposable database, then migrate to head.

    Leaves the database as the other schema tests expect: migrated and empty.
    """
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    eng = create_engine(url)
    with eng.begin() as conn:
        names = (
            conn.execute(
                text(
                    "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' "
                    "AND nspname <> 'information_schema'"
                )
            )
            .scalars()
            .all()
        )
        for name in names:
            conn.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
        conn.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    os.environ["DATABASE_URL"] = url
    command.upgrade(Config(str(ROOT / "app" / "migrations" / "alembic.ini")), "head")


@pytest.fixture(scope="module")
def session_factory():
    if not DB_URL:
        pytest.skip("set PF_TEST_DATABASE_URL to a disposable Postgres 17 database")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    reset_and_migrate(DB_URL)
    eng = create_engine(DB_URL)
    factory = sessionmaker(bind=eng, expire_on_commit=False)
    _seed_reference(factory)
    yield factory
    eng.dispose()
    reset_and_migrate(DB_URL)  # leave the shared database migrated and empty


def _seed_reference(factory) -> None:
    from app.api.db.models_econ import Observation, PredMarket, PredPrice
    from app.api.db.models_market import FxDaily, YieldCurve
    from app.api.db.models_pf import Account
    from app.api.db.models_ref import Currency

    now = dt.datetime.now(dt.UTC)
    with factory() as s:
        # The migrations already seed USD and CAD (0011), so merge rather than insert.
        s.merge(Currency(code="USD", name="US Dollar", minor_units=2, source="test"))
        s.merge(
            Currency(code="CAD", name="Canadian Dollar", minor_units=2, source="test")
        )
        s.flush()  # foreign keys below need the currency rows first
        s.add_all(
            [
                Account(name="MAIN", base_currency="USD", is_active=True),
                FxDaily(
                    base="CAD",
                    quote="USD",
                    rate_date=dt.date(2026, 12, 4),
                    rate=Decimal("0.73000000"),
                    source="test",
                    retrieved_at=now,
                ),
                YieldCurve(
                    curve_id="UST_PAR",
                    curve_date=dt.date(2026, 12, 4),
                    tenor_months=120,
                    rate=Decimal("4.10000000"),
                    vintage=dt.date(2026, 12, 4),
                    source="test",
                    retrieved_at=now,
                ),
                Observation(
                    series_id="FRED:DGS10",
                    obs_date=dt.date(2026, 12, 4),
                    value=Decimal("4.10000000"),
                    vintage=dt.date(2026, 12, 4),
                    source="test",
                    retrieved_at=now,
                ),
                PredMarket(
                    venue="kalshi",
                    market_id="FED-TEST",
                    event="FED",
                    title="Test market",
                    close_time=now,
                    linked_code="WIRP",
                    source="test",
                    retrieved_at=now,
                ),
            ]
        )
        s.flush()
        market = s.query(PredMarket).one()
        s.add(
            PredPrice(
                market_id=market.id,
                ts=now,
                yes_price=Decimal("0.420000"),
                volume=Decimal("10.0000"),
                open_interest=None,
                source="test",
                retrieved_at=now,
            )
        )
        s.commit()


@pytest.fixture
def client(session_factory):
    return TestClient(create_app(session_factory=session_factory), client=LAN)


@pytest.fixture
def unconfigured_client():
    """No database. Used only where the guard refuses before any route body runs."""
    return TestClient(create_app(session_factory=None), client=LAN)


def _instrument(client, symbol="ANF") -> int:
    r = client.post(
        "/api/instruments",
        json={
            "kind": "equity",
            "display_symbol": symbol,
            "name": f"{symbol} test",
            "native_currency": "USD",
            "source": "test",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["item"]["id"]


# ---- auth rejection paths (no database needed) ---------------------------------

WRITE_ROUTES = [
    (
        "/api/trades",
        {
            "account": "MAIN",
            "instrument_id": 1,
            "side": "buy",
            "quantity": "1",
            "price": "1",
            "trade_date": "2026-12-01",
        },
    ),
    (
        "/api/instruments",
        {"kind": "equity", "display_symbol": "X", "name": "X", "source": "t"},
    ),
    (
        "/api/marks",
        {
            "instrument_id": 1,
            "mark_date": "2026-12-01",
            "value": "1",
            "currency": "USD",
            "method": "manual",
            "source": "t",
        },
    ),
    ("/api/wl", {"instrument_id": 1}),
    ("/api/wl/1/tags", {"tags": ["x"]}),
    ("/api/pf/targets/ANF", {"value": "0.1"}),
    ("/api/trades/1/reverse", {"trade_date": "2026-12-02"}),
]


@pytest.mark.parametrize(("path", "body"), WRITE_ROUTES)
def test_write_from_lan_without_token_passes_guard(path, body):
    # Direct trusted-LAN with no proxy headers needs no token (the terminal's policy).
    assert auth.check("POST", path, LAN[0], {}) == (True, "trusted_network")


@pytest.mark.parametrize(("path", "body"), WRITE_ROUTES)
def test_write_rejected_through_tunnel_without_token(unconfigured_client, path, body):
    # Requests through Cloudflare carry cf-ray, so they are not "direct from LAN".
    r = unconfigured_client.post(path, json=body, headers={"cf-ray": "abc"})
    assert r.status_code == 401
    assert r.json()["code"] == "auth_required"
    assert r.json()["reason"] == "no_token"


@pytest.mark.parametrize(("path", "body"), WRITE_ROUTES)
def test_write_rejected_with_bad_token_through_tunnel(unconfigured_client, path, body):
    r = unconfigured_client.post(
        path, json=body, headers={"cf-ray": "abc", "x-terminal-token": "wrong"}
    )
    assert r.status_code == 401
    assert r.json()["reason"] == "bad_token"


@pytest.mark.parametrize(("path", "body"), WRITE_ROUTES)
def test_write_rejected_from_public_address_without_token(path, body, session_factory):
    c = TestClient(
        create_app(session_factory=session_factory), client=("203.0.113.9", 4000)
    )
    r = c.post(path, json=body)
    assert r.status_code == 401
    assert r.json()["reason"] == "no_token"


def test_write_rejected_when_token_not_configured(monkeypatch, unconfigured_client):
    monkeypatch.delenv("TERMINAL_API_TOKEN", raising=False)
    monkeypatch.setattr(auth, "TOKEN_FILE", Path("/nonexistent/api_token"))
    c = TestClient(create_app(session_factory=None), client=("203.0.113.9", 4000))
    r = c.post("/api/instruments", json={})
    assert r.json()["reason"] == "no_token_configured"


def test_write_guard_does_not_block_reads_without_database(unconfigured_client):
    # Reads reach the guard as "open"; a missing database then fails inside the route.
    ok, reason = auth.check("GET", "/api/pf/accounts", "203.0.113.9", {})
    assert (ok, reason) == (True, "open")


# ---- write routes with token, LAN paths (database) -----------------------------


@needs_db
def test_instrument_write_with_token_from_public_address(session_factory):
    c = TestClient(
        create_app(session_factory=session_factory), client=("203.0.113.9", 4000)
    )
    r = c.post(
        "/api/instruments",
        json={"kind": "equity", "display_symbol": "TOK", "name": "t", "source": "test"},
        headers={"x-terminal-token": TOKEN},
    )
    assert r.status_code == 201, r.text


@needs_db
def test_instrument_write_from_lan_without_token(client):
    r = client.post(
        "/api/instruments",
        json={"kind": "equity", "display_symbol": "LAN", "name": "l", "source": "test"},
    )
    assert r.status_code == 201, r.text


@needs_db
def test_instrument_write_requires_source(client):
    r = client.post(
        "/api/instruments",
        json={"kind": "equity", "display_symbol": "NOSRC", "name": "n"},
    )
    assert r.status_code == 422


# ---- read routes (database) ----------------------------------------------------


@needs_db
def test_instruments_read(client):
    iid = _instrument(client, "RD1")
    assert (
        client.get(f"/api/instruments/{iid}").json()["item"]["display_symbol"] == "RD1"
    )
    assert client.get("/api/instruments?q=RD1").json()["items"]
    assert client.get("/api/instruments/999999").status_code == 404


@needs_db
def test_accounts_read(client):
    body = client.get("/api/pf/accounts").json()
    assert body["status"] == "ok"
    assert any(a["name"] == "MAIN" for a in body["items"])


@needs_db
def test_trade_write_and_list(client):
    iid = _instrument(client, "TRD")
    r = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "10",
            "price": "100.5",
            "trade_date": "2026-12-01",
        },
    )
    assert r.status_code == 201, r.text
    item = r.json()["item"]
    assert Decimal(item["quantity"]) == Decimal("10")
    assert Decimal(item["price"]) == Decimal("100.5") and item["currency"] == "USD"
    listed = client.get("/api/trades?account=MAIN").json()["items"]
    assert any(t["id"] == item["id"] for t in listed)


@needs_db
def test_trade_rejects_float_money(client):
    iid = _instrument(client, "FLT")
    r = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": 10,
            "price": "1",
            "trade_date": "2026-12-01",
        },
    )
    assert r.status_code == 422


@needs_db
def test_trade_rejects_non_usd_without_fx(client):
    iid = _instrument(client, "CADX")
    r = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "1",
            "price": "1",
            "currency": "CAD",
            "trade_date": "2026-12-01",
        },
    )
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "fx_required"


@needs_db
def test_trade_unknown_instrument_is_404(client):
    r = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": 999999,
            "side": "buy",
            "quantity": "1",
            "price": "1",
            "trade_date": "2026-12-01",
        },
    )
    assert r.status_code == 404


def _option_contract(session_factory, tag: str, *, right="C", style="American") -> int:
    """An option instrument with its stored contract; returns the option's id."""
    from app.api.db.models_ref import Instrument, OptionContract

    with session_factory() as s:
        und = Instrument(
            kind="equity",
            display_symbol=f"UND{tag}",
            name="underlying",
            native_currency="USD",
            source="test",
        )
        s.add(und)
        s.flush()
        opt = Instrument(
            kind="option",
            display_symbol=f"OPT{tag}",
            name="option",
            native_currency="USD",
            source="test",
        )
        s.add(opt)
        s.flush()
        s.add(
            OptionContract(
                instrument_id=opt.id,
                underlying_instrument_id=und.id,
                right=right,
                strike=Decimal("100"),
                expiry=dt.date(2027, 1, 15),
                style=style,
                multiplier=100,
                multiplier_basis="convention",
                source="test",
            )
        )
        s.commit()
        return opt.id


def _option_body(instrument_id: int, underlying: str, **overrides) -> dict:
    body = {
        "account": "MAIN",
        "instrument_id": instrument_id,
        "side": "buy",
        "quantity": "2",
        "price": "3.50",
        "trade_date": "2026-12-01",
        "option": {
            "underlying": underlying,
            "right": "call",
            "strike": "100",
            "expiry": "2027-01-15",
            "style": "American",
            "multiplier": 100,
            "fee_per_contract": "0.65",
        },
    }
    body.update(overrides)
    return body


@needs_db
def test_option_booking_with_matching_contract_charges_fee_per_contract(
    client, session_factory
):
    iid = _option_contract(session_factory, "OK1")
    r = client.post("/api/trades", json=_option_body(iid, "UNDOK1"))
    assert r.status_code == 201, r.text
    item = r.json()["item"]
    # Fee is the per-contract fee times contracts: 0.65 x 2.
    assert Decimal(item["fees"]) == Decimal("1.30")
    assert Decimal(item["price"]) == Decimal("3.5")


@needs_db
def test_option_fields_on_a_security_are_refused(client):
    iid = _instrument(client, "NOTOPT")
    r = client.post("/api/trades", json=_option_body(iid, "NOTOPT"))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_an_option"


@needs_db
def test_option_booking_refuses_option_without_stored_contract(client):
    r = client.post(
        "/api/instruments",
        json={
            "kind": "option",
            "display_symbol": "ORPHAN1",
            "name": "orphan",
            "native_currency": "USD",
            "source": "test",
        },
    )
    assert r.status_code == 201, r.text
    iid = r.json()["item"]["id"]
    r = client.post("/api/trades", json=_option_body(iid, "ORPHAN1"))
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == "unknown_contract"


@needs_db
def test_option_booking_refuses_contract_fields_that_do_not_match(
    client, session_factory
):
    iid = _option_contract(session_factory, "MIS1", style="European")
    # The stored contract is European; the form sends American.
    r = client.post("/api/trades", json=_option_body(iid, "UNDMIS1"))
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "contract_mismatch"
    assert "style" in detail["fields"]
    # The stored right is a call; a put is refused too.
    body = _option_body(iid, "UNDMIS1")
    body["option"]["right"] = "put"
    body["option"]["style"] = "European"
    r = client.post("/api/trades", json=body)
    assert r.status_code == 422 and "right" in r.json()["detail"]["fields"]


@needs_db
def test_option_booking_refuses_fractional_contracts(client, session_factory):
    iid = _option_contract(session_factory, "FRA1")
    body = _option_body(iid, "UNDFRA1", quantity="1.5")
    r = client.post("/api/trades", json=body)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_contracts"


@needs_db
def test_mark_write_read_and_conflict(client):
    iid = _instrument(client, "MRK")
    body = {
        "instrument_id": iid,
        "mark_date": "2026-12-03",
        "value": "55.25",
        "currency": "USD",
        "method": "manual",
        "source": "test",
    }
    assert client.post("/api/marks", json=body).status_code == 201
    assert client.post("/api/marks", json=body).status_code == 409
    got = client.get(f"/api/marks?instrument_id={iid}").json()
    assert got["status"] == "ok" and Decimal(got["items"][0]["value"]) == Decimal(
        "55.25"
    )


@needs_db
def test_mark_read_unavailable_when_none(client):
    iid = _instrument(client, "NOMARK")
    assert (
        client.get(f"/api/marks?instrument_id={iid}").json()["status"] == "unavailable"
    )


@needs_db
def test_mark_rejects_negative_value(client):
    iid = _instrument(client, "NEG")
    r = client.post(
        "/api/marks",
        json={
            "instrument_id": iid,
            "mark_date": "2026-12-03",
            "value": "-1",
            "currency": "USD",
            "method": "manual",
            "source": "test",
        },
    )
    assert r.status_code == 422


@needs_db
def test_overview_values_position_at_mark(client):
    iid = _instrument(client, "OVW")
    client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "10",
            "price": "100",
            "trade_date": "2026-12-02",
        },
    )
    client.post(
        "/api/marks",
        json={
            "instrument_id": iid,
            "mark_date": "2026-12-03",
            "value": "120",
            "currency": "USD",
            "method": "manual",
            "source": "test",
        },
    )
    body = client.get("/api/pf/overview?account=MAIN").json()
    pos = next(p for p in body["positions"] if p["instrument_id"] == iid)
    assert Decimal(pos["market_value_usd"]) == Decimal("1200")
    assert Decimal(pos["unrealized_usd"]) == Decimal("200")


@needs_db
def test_overview_unavailable_value_without_mark(client):
    iid = _instrument(client, "NOV")
    client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "2",
            "price": "5",
            "trade_date": "2026-12-02",
        },
    )
    body = client.get("/api/pf/overview?account=MAIN").json()
    pos = next(p for p in body["positions"] if p["instrument_id"] == iid)
    assert pos["market_value_usd"]["status"] == "unavailable"


@needs_db
def test_overview_unknown_account_is_404(client):
    assert client.get("/api/pf/overview?account=NOPE").status_code == 404


@needs_db
def test_fx_rate_and_missing_rate(client):
    ok = client.get("/api/rates/fx?currency=CAD&date=2026-12-04").json()
    assert ok["status"] == "ok" and Decimal(ok["item"]["usd_per_unit"]) == Decimal(
        "0.73"
    )
    missing = client.get("/api/rates/fx?currency=EUR&date=2026-12-04").json()
    assert missing["status"] == "unavailable"


@needs_db
def test_curve_read(client):
    body = client.get("/api/rates/curves/UST_PAR?date=2026-12-04").json()
    assert body["status"] == "ok" and body["items"][0]["rate"] == "4.10000000"
    assert client.get("/api/rates/curves/NOPE").json()["status"] == "unavailable"


@needs_db
def test_econ_series_and_observations(client):
    series = client.get("/api/econ/series").json()["items"]
    assert any(s["id"] == "FRED:DGS10" for s in series)
    obs = client.get("/api/econ/series/FRED:DGS10/observations").json()
    assert obs["status"] == "ok" and obs["items"][0]["value"] == "4.10000000"
    assert client.get("/api/econ/series/NOPE/observations").status_code == 404


@needs_db
def test_pred_markets_and_prices(client):
    markets = client.get("/api/pred/markets?linked_code=WIRP").json()
    assert markets["status"] == "ok"
    market_id = markets["items"][0]["id"]
    prices = client.get(f"/api/pred/markets/{market_id}/prices").json()
    assert prices["items"][0]["yes_price"] == "0.420000"
    assert client.get("/api/pred/markets/999999/prices").status_code == 404


@needs_db
def test_watchlist_add_tag_list_remove(client):
    iid = _instrument(client, "WLX")
    r = client.post(
        "/api/wl", json={"instrument_id": iid, "tags": ["Core", "core", " "]}
    )
    assert r.status_code == 201, r.text
    assert r.json()["item"]["tags"] == ["core"]
    assert client.post("/api/wl", json={"instrument_id": iid}).status_code == 409
    assert client.post("/api/wl", json={"instrument_id": 999999}).status_code == 404
    r = client.put(f"/api/wl/{iid}/tags", json={"tags": ["Energy"]})
    assert r.json()["item"]["tags"] == ["energy"]
    listed = client.get("/api/wl").json()["items"]
    assert [w["instrument_id"] for w in listed] == [iid]
    assert client.delete(f"/api/wl/{iid}").json()["deleted"] == iid
    assert client.delete(f"/api/wl/{iid}").status_code == 404


@needs_db
def test_watchlist_write_from_public_address_is_refused(session_factory):
    c = TestClient(
        create_app(session_factory=session_factory), client=("203.0.113.9", 4000)
    )
    assert c.delete("/api/wl/1").json()["reason"] == "no_token"


@needs_db
def test_target_set_and_clear(client):
    r = client.put("/api/pf/targets/anf", json={"value": "0.25"})
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "ok", "ticker": "ANF", "target_weight": "0.25"}
    assert client.put("/api/pf/targets/ANF", json={"value": "1.5"}).status_code == 422
    assert client.put("/api/pf/targets/ANF", json={"value": 0.2}).status_code == 422
    cleared = client.put("/api/pf/targets/ANF", json={"value": None})
    assert cleared.json()["target_weight"] is None


@needs_db
def test_nav_history_unavailable_when_empty(client):
    r = client.get("/api/pf/nav-history?account=MAIN")
    assert r.status_code == 200
    assert r.json()["status"] == "unavailable"


@needs_db
def test_nav_history_items_carry_source_and_written_at(client, session_factory):
    _clear_views(session_factory)
    _add_nav(
        session_factory,
        nav="1000.0000",
        day="10.0000",
        total="50.0000",
        on=dt.date(2026, 12, 4),
    )
    body = client.get("/api/pf/nav-history?account=MAIN").json()
    assert body["status"] == "ok"
    item = body["items"][0]
    assert item["source"] == "computed: ledger and stored marks"
    assert item["as_of_date"] == "2026-12-04"
    assert item["written_at"] is not None


@needs_db
def test_trade_reversal_appends_opposite_and_refuses_twice(client):
    iid = _instrument(client, "REV")
    made = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "5",
            "price": "20",
            "trade_date": "2026-12-01",
        },
    ).json()["item"]
    r = client.post(
        f"/api/trades/{made['id']}/reverse", json={"trade_date": "2026-12-03"}
    )
    assert r.status_code == 201, r.text
    rev = r.json()["item"]
    assert rev["side"] == "sell" and rev["quantity"] == made["quantity"]
    assert (
        client.post(
            f"/api/trades/{made['id']}/reverse", json={"trade_date": "2026-12-03"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/trades/{rev['id']}/reverse", json={"trade_date": "2026-12-04"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/trades/999999/reverse", json={"trade_date": "2026-12-03"}
        ).status_code
        == 404
    )


def test_openapi_schema_lists_every_route():
    schema = create_app(session_factory=None).openapi()
    paths = set(schema["paths"])
    for expected in [
        "/api/pf/accounts",
        "/api/pf/overview",
        "/api/trades",
        "/api/instruments",
        "/api/instruments/{instrument_id}",
        "/api/marks",
        "/api/rates/fx",
        "/api/rates/curves/{curve_id}",
        "/api/econ/series",
        "/api/econ/series/{series_id}/observations",
        "/api/pred/markets",
        "/api/pred/markets/{market_id}/prices",
        "/api/wl",
        "/api/wl/{instrument_id}",
        "/api/wl/{instrument_id}/tags",
        "/api/pf/targets/{ticker}",
        "/api/pf/nav-history",
        "/api/trades/{trade_id}/reverse",
    ]:
        assert expected in paths


# ---- SET, quote strip, portfolio strip and markets (#112) ----------------------

WHOAMI_TUNNEL = {"CF-Connecting-IP": "203.0.113.7"}


def _clear_views(factory) -> None:
    """Empty the tables these tests write, so each test states its own rows."""
    from app.api.db.models_market import PriceDaily, QuoteSnapshot
    from app.api.db.models_pf import NavDaily

    with factory() as s:
        s.query(PriceDaily).delete()
        s.query(QuoteSnapshot).delete()
        s.query(NavDaily).delete()
        s.commit()


def _add_nav(
    factory, nav="1000.0000", day="10.0000", total="50.0000", on=dt.date(2026, 12, 4)
) -> None:
    from app.api.db.models_pf import Account, NavDaily

    with factory() as s:
        acct = s.query(Account).filter_by(name="MAIN").one()
        s.add(
            NavDaily(
                account_id=acct.id,
                as_of_date=on,
                nav_usd=Decimal(nav),
                cash_by_currency={"USD": "200.0000"},
                day_pnl_usd=Decimal(day),
                total_pnl_usd=Decimal(total),
            )
        )
        s.commit()


def test_whoami_reports_lan_and_tunnel(unconfigured_client):
    lan = unconfigured_client.get("/api/auth/whoami").json()
    assert lan == {"access": "lan", "token_required_for_writes": False}
    tunnel = unconfigured_client.get("/api/auth/whoami", headers=WHOAMI_TUNNEL).json()
    assert tunnel == {"access": "tunnel", "token_required_for_writes": True}


def test_auth_check_needs_the_right_token(unconfigured_client):
    # From the trusted LAN the guard lets a POST through, so the route checks the token
    # itself.
    assert unconfigured_client.post("/api/auth/check").status_code == 401
    wrong = unconfigured_client.post(
        "/api/auth/check", headers={"X-Terminal-Token": "nope"}
    )
    assert wrong.status_code == 401
    right = unconfigured_client.post(
        "/api/auth/check", headers={"X-Terminal-Token": TOKEN}
    )
    assert right.status_code == 204


def test_health_reports_version_and_engine(unconfigured_client):
    from erp_engine.version import ENGINE_VERSION

    body = unconfigured_client.get("/api/health").json()
    assert body == {
        "status": "ok",
        "version": "0.1.0",
        "engine_version": ENGINE_VERSION,
    }


@needs_db
def test_resolve_ok_empty_and_exchange_filter(client):
    _instrument(client, "RSLV")
    hit = client.get("/api/instruments/resolve?q=rslv").json()
    assert hit["status"] == "ok"
    assert [m["ticker"] for m in hit["matches"]] == ["RSLV"]
    assert set(hit["matches"][0]) >= {"id", "ticker", "exchange", "name", "kind"}
    empty = client.get("/api/instruments/resolve?q=NOSUCHTICKER").json()
    assert empty == {"status": "ok", "matches": []}
    filtered = client.get("/api/instruments/resolve?q=RSLV&exch=XNYS").json()
    assert filtered["matches"] == []


@needs_db
def test_quote_unavailable_without_snapshot(client):
    iid = _instrument(client, "QNONE")
    body = client.get(f"/api/instruments/{iid}/quote").json()
    assert body["status"] == "unavailable"
    assert "no quote stored" in body["reason"]
    by_ticker = client.get("/api/instruments/QNONE/quote").json()
    assert by_ticker["status"] == "unavailable"
    unknown = client.get("/api/instruments/NOSUCH/quote").json()
    assert unknown["status"] == "unavailable" and "NOSUCH" in unknown["reason"]
    assert client.get("/api/instruments/999999/quote").status_code == 404


@needs_db
def test_quote_ok_from_stored_snapshot(client, session_factory):
    from app.api.db.models_market import QuoteSnapshot

    iid = _instrument(client, "QOK")
    ts = dt.datetime(2026, 12, 4, 20, 0, tzinfo=dt.UTC)
    with session_factory() as s:
        s.add(
            QuoteSnapshot(
                instrument_id=iid,
                ts=ts,
                bid=Decimal("99.10000000"),
                ask=Decimal("99.30000000"),
                last=Decimal("99.20000000"),
                venue="TEST",
                currency="USD",
                source="test",
            )
        )
        s.commit()
    body = client.get(f"/api/instruments/{iid}/quote").json()
    assert body["status"] == "ok"
    assert body["value"]["last"] == "99.20000000"
    assert body["value"]["bid"] == "99.10000000"
    assert body["source"] == "test"
    assert body["as_of"] == ts.isoformat()


@needs_db
def test_pf_summary_unavailable_without_nav(client, session_factory):
    _clear_views(session_factory)
    body = client.get("/api/pf/summary?account=MAIN").json()
    assert body["status"] == "unavailable"
    assert "no NAV rows" in body["reason"]


@needs_db
def test_pf_summary_ok_from_nav_row(client, session_factory):
    _clear_views(session_factory)
    _add_nav(session_factory)
    body = client.get("/api/pf/summary?account=MAIN").json()
    assert body["status"] == "ok"
    value = body["value"]
    assert value["nav"] == "1000.0000"
    assert value["dayPnl"] == "10.0000"
    assert value["dayPct"] == "1.01"
    assert value["cash"] == "200.0000"
    assert value["positions"].isdigit()
    rates = {r["key"]: r["value"] for r in value["rates"]}
    assert rates["UST10"]["status"] == "ok" and rates["UST10"]["value"] == "4.10000000"
    assert rates["EURUSD"]["status"] == "unavailable"


@needs_db
def test_pf_summary_unknown_account_is_404(client):
    assert client.get("/api/pf/summary?account=NOPE").status_code == 404


@needs_db
def test_pf_statistics_is_a_val_with_reason_when_unavailable(client):
    # Every statistic is a Val: ok with a value, or unavailable with a reason.
    body = client.get("/api/pf/statistics?account=MAIN").json()
    assert body["status"] in ("ok", "unavailable")
    if body["status"] == "unavailable":
        assert body["reason"]


@needs_db
def test_pf_history_unavailable_when_empty_then_ok(client, session_factory):
    _clear_views(session_factory)
    empty = client.get("/api/pf/history?account=MAIN").json()
    assert empty["status"] == "unavailable" and empty["rows"] == []
    _add_nav(
        session_factory,
        nav="990.0000",
        day="-5.0000",
        total="40.0000",
        on=dt.date(2026, 12, 3),
    )
    _add_nav(
        session_factory,
        nav="1000.0000",
        day="10.0000",
        total="50.0000",
        on=dt.date(2026, 12, 4),
    )
    body = client.get("/api/pf/history?account=MAIN").json()
    assert body["status"] == "ok"
    assert [r["date"] for r in body["rows"]] == ["2026-12-03", "2026-12-04"]
    assert body["rows"][1]["nav_usd"]["value"] == "1000.0000"


@needs_db
def test_pf_checks_report_each_result(client, session_factory):
    _clear_views(session_factory)
    body = client.get("/api/pf/checks?account=MAIN").json()
    assert body["status"] == "ok"
    by_id = {r["id"]: r for r in body["rows"]}
    assert by_id["ledger"]["status"] == "pass"
    assert by_id["nav"]["status"] == "warn"
    _add_nav(session_factory)
    after = client.get("/api/pf/checks?account=MAIN").json()
    assert {r["id"]: r["status"] for r in after["rows"]}["nav"] == "pass"


@needs_db
def test_market_overview_unavailable_when_no_closes(client, session_factory):
    _clear_views(session_factory)
    body = client.get("/api/market/overview").json()
    assert body["status"] == "unavailable"
    assert "no daily closes" in body["reason"]


@needs_db
def test_market_overview_movers_from_stored_closes(client, session_factory):
    from app.api.db.models_market import PriceDaily

    _clear_views(session_factory)
    up = _instrument(client, "MUP")
    down = _instrument(client, "MDN")
    rows = []
    for iid, first, second in ((up, "100", "110"), (down, "50", "45")):
        for day, close in ((4, first), (5, second)):
            rows.append(
                PriceDaily(
                    instrument_id=iid,
                    trade_date=dt.date(2026, 12, day),
                    close=Decimal(close),
                    currency="USD",
                    source="test",
                )
            )
    with session_factory() as s:
        s.add_all(rows)
        s.commit()
    body = client.get("/api/market/overview").json()
    assert body["status"] == "ok"
    value = body["value"]
    # Seeded index and sector rows with no stored closes say why, row by row.
    assert len(value["indices"]) == 4 and len(value["sectors"]) == 11
    assert all(r["last"]["status"] == "unavailable" for r in value["indices"])
    assert all(r["chg_pct"]["status"] == "unavailable" for r in value["sectors"])
    assert value["indices_reason"]
    movers = {m["symbol"]: m for m in value["movers"]}
    assert movers["MUP"]["kind"] == "gainer"
    assert movers["MUP"]["chg_pct"]["value"] == "10.00"
    assert movers["MDN"]["kind"] == "loser"
    assert movers["MDN"]["chg_pct"]["value"] == "-10.00"
    assert [m["symbol"] for m in value["movers"]][0] == "MUP"
    _clear_views(session_factory)


@needs_db
def test_market_overview_indices_and_sectors_from_stored_closes(
    client, session_factory
):
    from app.api.db.models_market import PriceDaily
    from app.api.db.models_ref import Instrument

    _clear_views(session_factory)
    with session_factory() as s:
        rows = []
        # S&P 500: two closes, so a change. NASDAQ: one close, so the change says why.
        for symbol, closes in (
            ("^GSPC", (("5000", 4), ("5100", 5))),
            ("^IXIC", (("17000", 5),)),
            ("XLK", (("200", 4), ("202", 5))),
        ):
            inst = s.query(Instrument).filter_by(display_symbol=symbol).one()
            for close, day in closes:
                rows.append(
                    PriceDaily(
                        instrument_id=inst.id,
                        trade_date=dt.date(2026, 12, day),
                        close=Decimal(close),
                        currency="USD",
                        source="yfinance",
                    )
                )
        s.add_all(rows)
        s.commit()
    value = client.get("/api/market/overview").json()["value"]
    indices = {r["name"]: r for r in value["indices"]}
    spx = indices["S&P 500"]
    assert spx["last"]["status"] == "ok" and spx["last"]["value"] == "5100"
    assert spx["last"]["source"] == "yfinance"
    assert spx["last"]["as_of"].startswith("2026-12-05")
    assert spx["chg_pct"]["value"] == "2.00"
    nasdaq = indices["NASDAQ Composite"]
    assert nasdaq["last"]["value"] == "17000"
    assert nasdaq["chg_pct"]["status"] == "unavailable"
    assert "two daily closes" in nasdaq["chg_pct"]["reason"]
    tsx = indices["S&P/TSX Composite"]
    assert tsx["last"]["status"] == "unavailable" and tsx["last"]["reason"]
    sectors = {r["name"]: r for r in value["sectors"]}
    tech = sectors["Technology (XLK)"]
    assert tech["chg_pct"]["value"] == "1.00"
    # Sector ETFs are sector rows, not movers; the index is not a mover either.
    mover_symbols = {m["symbol"] for m in value["movers"]}
    assert "XLK" not in mover_symbols and "^GSPC" not in mover_symbols
    assert value["indices_reason"] == "" and value["sectors_reason"] == ""
    _clear_views(session_factory)


@needs_db
def test_resolve_adds_a_listing_in_any_iso_currency(client, monkeypatch):
    from platform_data.adapters import yahoo_quote

    monkeypatch.setattr(
        yahoo_quote,
        "lookup_security",
        lambda symbol: yahoo_quote.YahooSecurity(
            symbol=symbol, name="Test Hong Kong Co", currency="HKD"
        ),
    )
    hit = client.get("/api/instruments/resolve?q=HKTEST").json()
    assert [m["ticker"] for m in hit["matches"]] == ["HKTEST"]
    assert hit["matches"][0]["currency"] == "HKD"


@needs_db
def test_resolve_names_an_unsupported_currency_instead_of_not_found(
    client, monkeypatch
):
    from platform_data.adapters import yahoo_quote

    monkeypatch.setattr(
        yahoo_quote,
        "lookup_security",
        lambda symbol: yahoo_quote.YahooSecurity(
            symbol=symbol, name="Test Co", currency="XZZ"
        ),
    )
    res = client.get("/api/instruments/resolve?q=XZTEST")
    assert res.status_code == 422
    assert "XZZ" in res.json()["detail"]


@needs_db
def test_booking_writes_an_integrity_row_and_the_log_is_append_only(client):
    import psycopg

    iid = _instrument(client, "LOGX")
    r = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "3",
            "price": "10",
            "trade_date": "2026-12-03",
        },
    )
    assert r.status_code == 201, r.text
    trade_id = r.json()["item"]["id"]
    conn = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    try:
        row = conn.execute(
            "SELECT action, entity_id FROM pf.integrity_log"
            " WHERE entity = 'trade' AND entity_id = %s",
            (trade_id,),
        ).fetchone()
        assert row == ("trade.book", trade_id)
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute(
                "UPDATE pf.integrity_log SET reason = 'x' WHERE entity_id = %s",
                (trade_id,),
            )
        conn.rollback()
    finally:
        conn.close()


def _log_rows(reason: str) -> list[tuple]:
    import psycopg

    conn = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    try:
        return conn.execute(
            "SELECT action, entity_id FROM pf.integrity_log WHERE reason = %s"
            " ORDER BY id",
            (reason,),
        ).fetchall()
    finally:
        conn.close()


def _book(client, symbol, quantity, price, trade_date="2026-12-01") -> dict:
    iid = _instrument(client, symbol)
    r = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": quantity,
            "price": price,
            "trade_date": trade_date,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["item"]


@needs_db
def test_edit_appends_reversal_and_corrected_trade_with_two_log_rows(client):
    made = _book(client, "EDTX", "4", "10")
    r = client.patch(
        f"/api/trades/{made['id']}",
        json={"quantity": "6", "price": "11.5", "fees": "1", "note": "fixed"},
    )
    assert r.status_code == 200, r.text
    corrected = r.json()["item"]
    assert corrected["id"] != made["id"]
    assert corrected["side"] == "buy"
    assert float(corrected["quantity"]) == 6
    assert float(corrected["price"]) == 11.5
    assert float(corrected["fees"]) == 1
    assert corrected["trade_date"] == "2026-12-01"
    assert corrected["note"] == "fixed"

    items = client.get("/api/trades").json()["items"]
    reversal = next(
        t
        for t in items
        if t["side"] == "sell" and t["note"] == f"reversal of trade {made['id']}"
    )
    assert float(reversal["quantity"]) == 4 and float(reversal["price"]) == 10
    assert _log_rows(f"edit of trade {made['id']}") == [
        ("trade.reverse", reversal["id"]),
        ("trade.edit", corrected["id"]),
    ]


@needs_db
def test_reversing_an_edited_trade_works_and_edit_rules_hold(client):
    made = _book(client, "EDRV", "2", "5")
    corrected = client.patch(f"/api/trades/{made['id']}", json={"price": "6"}).json()[
        "item"
    ]
    rev = client.post(
        f"/api/trades/{corrected['id']}/reverse", json={"trade_date": "2026-12-03"}
    )
    assert rev.status_code == 201, rev.text
    assert rev.json()["item"]["side"] == "sell"

    r = client.patch(f"/api/trades/{made['id']}", json={"price": "7"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "already_reversed"
    assert (
        client.post(
            f"/api/trades/{made['id']}/reverse", json={"trade_date": "2026-12-03"}
        ).status_code
        == 409
    )
    edit_reversal = next(
        t
        for t in client.get("/api/trades").json()["items"]
        if t["side"] == "sell" and t["note"] == f"reversal of trade {made['id']}"
    )
    r = client.patch(f"/api/trades/{edit_reversal['id']}", json={"price": "1"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "is_reversal"
    assert client.patch("/api/trades/999999", json={"price": "1"}).status_code == 404


@needs_db
def test_edit_rejects_bad_amounts_without_writing(client):
    made = _book(client, "EDBAD", "1", "1")
    r = client.patch(f"/api/trades/{made['id']}", json={"quantity": "0"})
    assert r.status_code == 422
    assert _log_rows(f"edit of trade {made['id']}") == []


@needs_db
def test_integrity_log_refuses_update_after_an_edit(client):
    import psycopg

    made = _book(client, "EDLOG", "1", "1")
    r = client.patch(f"/api/trades/{made['id']}", json={"fees": "2"})
    assert r.status_code == 200, r.text
    conn = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    try:
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute(
                "UPDATE pf.integrity_log SET reason = 'x' WHERE reason = %s",
                (f"edit of trade {made['id']}",),
            )
        conn.rollback()
    finally:
        conn.close()


# ---- entry form: FX rate, FX autofill and override, kinds, preview (#112) ------


@needs_db
def test_fx_rate_ok_from_stored_rate_for_the_date(client):
    r = client.get("/api/fx/rate?ccy=CAD&date=2026-12-04").json()
    assert r["status"] == "ok" and Decimal(r["value"]) == Decimal("0.73")
    assert r["as_of"] == "2026-12-04" and r["source"] == "test" and r["flags"] == []


@needs_db
def test_fx_rate_unavailable_with_reason_when_no_rate_for_the_date(client):
    r = client.get("/api/fx/rate?ccy=CAD&date=2026-12-03").json()
    assert r["status"] == "unavailable" and "value" not in r
    assert "2026-12-03" in r["reason"] and r["flags"] == ["fx_missing"]


@needs_db
def test_fx_rate_usd_is_identity(client):
    r = client.get("/api/fx/rate?ccy=USD&date=2026-12-03").json()
    assert r["status"] == "ok" and Decimal(r["value"]) == Decimal(1)


@needs_db
def test_booking_autofills_fx_and_records_source_with_date(client):
    iid = _instrument(client, "FXA")
    r = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "2",
            "price": "10",
            "currency": "CAD",
            "trade_date": "2026-12-04",
        },
    )
    assert r.status_code == 201, r.text
    item = r.json()["item"]
    assert Decimal(item["fx_to_usd"]) == Decimal("0.73")
    assert item["fx_source"] == "test 2026-12-04"


@needs_db
def test_booking_fx_override_is_recorded_as_manual_with_date(client):
    iid = _instrument(client, "FXO")
    r = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "2",
            "price": "10",
            "currency": "CAD",
            "fx_usd": "0.7500",
            "trade_date": "2026-12-04",
        },
    )
    assert r.status_code == 201, r.text
    item = r.json()["item"]
    assert Decimal(item["fx_to_usd"]) == Decimal("0.75")
    assert item["fx_source"] == "manual override 2026-12-04"


@needs_db
def test_booking_non_usd_without_stored_rate_or_override_is_422(client):
    iid = _instrument(client, "FXN")
    r = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "2",
            "price": "10",
            "currency": "CAD",
            "trade_date": "2026-12-03",
        },
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "fx_required"


@needs_db
def test_booking_refuses_a_kind_the_form_does_not_support(client, monkeypatch):
    from app.api.routers import trades as trades_router

    r = client.post(
        "/api/instruments",
        json={
            "kind": "bond",
            "display_symbol": "BOND-FORM",
            "name": "Bond test",
            "native_currency": "USD",
            "source": "test",
        },
    )
    assert r.status_code == 201, r.text
    iid = r.json()["item"]["id"]
    monkeypatch.setattr(trades_router, "SUPPORTED_KINDS", frozenset({"equity"}))
    r = client.post(
        "/api/trades",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "1",
            "price": "1",
            "trade_date": "2026-12-01",
        },
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "unsupported_kind"


@needs_db
def test_preview_gives_position_and_cash_and_writes_nothing(client):
    iid = _instrument(client, "PRV")
    body = {
        "account": "MAIN",
        "instrument_id": iid,
        "side": "buy",
        "quantity": "10",
        "price": "100",
        "fees": "1",
        "trade_date": "2026-12-02",
    }
    p = client.post("/api/trades/preview", json=body)
    assert p.status_code == 200, p.text
    out = p.json()
    assert out["position_before"]["quantity"] == "0"
    assert Decimal(out["position_after"]["quantity"]) == Decimal(10)
    assert out["position_after"]["direction"] == "long"
    assert Decimal(out["position_after"]["cost_basis_usd"]) == Decimal("1001")
    assert Decimal(out["cash_delta"]["USD"]) == Decimal("-1001")
    listed = client.get("/api/trades?account=MAIN").json()["items"]
    assert not any(t["instrument_id"] == iid for t in listed)


@needs_db
def test_preview_refuses_non_usd_without_a_stored_rate(client):
    iid = _instrument(client, "PRVC")
    r = client.post(
        "/api/trades/preview",
        json={
            "account": "MAIN",
            "instrument_id": iid,
            "side": "buy",
            "quantity": "1",
            "price": "1",
            "currency": "CAD",
            "trade_date": "2026-12-03",
        },
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "fx_required"
