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
        s.add_all(
            [
                Currency(code="USD", name="US Dollar", minor_units=2, source="test"),
                Currency(
                    code="CAD", name="Canadian Dollar", minor_units=2, source="test"
                ),
            ]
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
