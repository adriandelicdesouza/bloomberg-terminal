"""Regression tests for the assessment issues fixed on 2026-11-23."""

import asyncio
import sys
import time
import types

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend import main
from backend import portfolio_api as pa
from backend import portfolio_engine as pe
from tests.test_dcf_historical_periods import mock_dcf_data


@pytest.fixture
def client():
    return TestClient(main.app, raise_server_exceptions=False)


@pytest.fixture
def local_client():
    """A client straight from loopback, which the write-auth policy trusts (#25)."""
    return TestClient(
        main.app, raise_server_exceptions=False, client=("127.0.0.1", 50000)
    )


# ── #34 security hygiene ─────────────────────────────────────────────────────
def test_unknown_api_route_is_json_404(client):
    r = client.get("/api/doesnotexist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")


def test_spa_route_still_serves_html_with_csp(client):
    r = client.get("/portfolio")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    csp = r.headers["content-security-policy"]
    assert "object-src 'none'" in csp and "frame-ancestors 'self'" in csp


def test_unhandled_exception_hides_detail(client):
    @main.app.get("/api/_test_boom")
    def boom():
        raise RuntimeError("secret internal path /etc/thing")

    # Catch-all route was registered first; move the test route ahead of it.
    main.app.router.routes.insert(0, main.app.router.routes.pop())
    r = client.get("/api/_test_boom")
    assert r.status_code == 500
    body = r.json()
    assert "secret" not in r.text and body["request_id"]


def test_no_personal_sec_contact_in_source():
    src = open(main.__file__).read()
    assert "@gmail" not in src


# ── #36 overview ─────────────────────────────────────────────────────────────
def test_overview_tsx_label_and_unknown_change(monkeypatch):
    monkeypatch.setattr(
        main, "fetch_quote", lambda t: {"ticker": t, "price": 1.0, "change_pct": None}
    )
    out = main.market_overview()
    data = {d["ticker"]: d for d in out["data"]}
    assert data["XIU.TO"]["label"] == "TSX"
    assert data["XIU.TO"]["change_pct"] is None
    # The ticker strip and the cards show different instruments (#36).
    assert not {d["ticker"] for d in out["strip"]} & set(data)
    assert len(out["strip"]) >= 6


# ── #31 macro / news caching ─────────────────────────────────────────────────
def test_all_failed_macro_not_cached(monkeypatch):
    stored = {}
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(
        main, "cache_set", lambda table, key, val: stored.setdefault(key, val)
    )
    monkeypatch.setattr(main, "_macro_rows", lambda sid, limit=24: [])
    monkeypatch.setattr(main, "fetch_boc_rate", lambda: {})
    out = main.get_macro_data()
    assert "all_macro" not in stored
    assert all(v["error"] == "unavailable" for k, v in out.items() if k != "boc_rate")


def test_macro_fetch_is_concurrent_and_cached_on_success(monkeypatch):
    stored = {}
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(
        main, "cache_set", lambda table, key, val: stored.setdefault(key, val)
    )

    def slow(sid, limit=24):
        time.sleep(0.2)
        return [{"date": "2026-01-01", "value": 1.0}]

    monkeypatch.setattr(main, "_macro_rows", slow)
    monkeypatch.setattr(main, "fetch_boc_rate", lambda: {})
    n = len({**main.FRED_SERIES, **main.EXTRA_FRED_SERIES})
    t0 = time.time()
    main.get_macro_data()
    assert time.time() - t0 < 0.2 * n / 2  # well under the sequential time
    assert "all_macro" in stored


def test_empty_news_not_cached(monkeypatch):
    import urllib.request

    stored = {}
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(
        main, "cache_set", lambda table, key, val: stored.setdefault(key, val)
    )
    monkeypatch.setattr(main.time, "sleep", lambda s: None)

    def fail(*a, **k):
        raise OSError("down")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    assert main.fetch_news() == []
    assert "news_feed" not in stored


# ── #30 websocket broadcast off the event loop ───────────────────────────────
def test_broadcast_does_not_block_event_loop(monkeypatch):
    monkeypatch.setattr(
        main, "market_overview", lambda: (time.sleep(0.5), {"data": []})[1]
    )

    class WS:
        async def send_text(self, m):
            pass

    monkeypatch.setattr(main, "connected_clients", [WS()])
    real_sleep = asyncio.sleep

    async def fast_sleep(s):
        await real_sleep(0)

    monkeypatch.setattr(main.asyncio, "sleep", fast_sleep)

    async def run():
        task = asyncio.create_task(main.broadcast_prices())
        await real_sleep(0.05)  # broadcast is now inside the slow call
        t0 = time.perf_counter()
        await real_sleep(0.01)
        lag = time.perf_counter() - t0
        task.cancel()
        return lag

    assert asyncio.run(run()) < 0.2


# ── #13 trade-date pricing ───────────────────────────────────────────────────
def _series():
    idx = pd.to_datetime(
        ["2026-09-30", "2026-10-01", "2026-10-02", "2026-10-05", "2026-11-20"]
    )
    return pd.Series([100.0, 105.0, 110.0, 120.0, 190.0], index=idx)


def test_close_on_trade_date():
    assert pa.close_on_or_before(_series(), "2026-10-02") == 110.0


def test_weekend_uses_previous_close():
    assert pa.close_on_or_before(_series(), "2026-10-04") == 110.0


@pytest.fixture
def pf_state(monkeypatch, tmp_path):
    state = {
        "trades": [],
        "config": {"initial_capital": 10000},
        "symbols": {},
        "groups": {},
    }
    saved = {}
    monkeypatch.setattr(pa, "load", lambda: state)
    monkeypatch.setattr(pa, "save", lambda s: saved.update(s))
    monkeypatch.setattr(
        pa,
        "market",
        lambda st, tks, start: {
            "close": pd.DataFrame({"AAA": _series()}),
            "bench": {},
            "fx": None,
        },
    )
    return state


def test_backdated_trade_without_price_uses_trade_date_close(pf_state):
    out = pa.add_trade(
        pa.TradeIn(date="2026-10-02", ticker="aaa", action="BUY", quantity=1)
    )
    assert (
        out["trade"]["fill_price"] == 110.0 and out["trade"]["price_source"] == "market"
    )
    assert out["row"]["price_source"] == "market"


def test_explicit_price_is_stored_unchanged(pf_state):
    out = pa.add_trade(
        pa.TradeIn(
            date="2026-10-02", ticker="AAA", action="BUY", quantity=1, fill_price=77.5
        )
    )
    assert (
        out["trade"]["fill_price"] == 77.5 and out["trade"]["price_source"] == "manual"
    )


# ── #14 return on invested capital ───────────────────────────────────────────
def test_return_on_invested_example_from_issue():
    t = [
        {
            "id": "1",
            "date": "2026-01-01",
            "ticker": "A",
            "action": "BUY",
            "quantity": 10,
            "fill_price": 10,
        },
        {
            "id": "2",
            "date": "2026-01-02",
            "ticker": "A",
            "action": "SELL",
            "quantity": 10,
            "fill_price": 20,
        },
        {
            "id": "3",
            "date": "2026-01-03",
            "ticker": "B",
            "action": "BUY",
            "quantity": 10,
            "fill_price": 10,
        },
    ]
    L = pe.run_ledger(t, 1000)
    h = pe.build_holdings(L, {"B": 10.0}, {}, {}, {})
    s = pe.summarize(L, h, 1000)
    assert s["return_on_cost"] == pytest.approx(0.50)
    assert s["invested_total"] == 200
    d = pe.dashboard(h)
    check = next(
        c
        for c in pe.checks(L, h, s, d, 1000)
        if c["name"] == "Return on cost reconciliation"
    )
    assert check["ok"]


# ── #16 / #18 DCF historicals ────────────────────────────────────────────────
def _dcf(monkeypatch, info_overrides=None, data=None):
    from tests.test_dcf_historical_periods import FakeTicker

    class T(FakeTicker):
        def __init__(self, ticker):
            super().__init__(ticker)
            for k, v in (info_overrides or {}).items():
                if v is None:
                    self.info.pop(k, None)
                else:
                    self.info[k] = v

    mod = types.ModuleType("yfinance")
    mod.Ticker = T
    monkeypatch.setitem(sys.modules, "yfinance", mod)
    monkeypatch.setattr(main, "cache_get", lambda *a: None)
    monkeypatch.setattr(main, "cache_set", lambda *a: None)
    monkeypatch.setattr(
        main, "fetch_sec_historicals", lambda t: data or mock_dcf_data()
    )
    monkeypatch.setattr(main, "fetch_fred_series", lambda s, limit=1: [{"value": 4.5}])
    return main.fetch_dcf_historicals("TEST")


def test_missing_share_count_is_not_one(monkeypatch):
    r = _dcf(monkeypatch, {"sharesOutstanding": None, "marketCap": None})
    assert r["shares"] is None and r["shares_source"] == "unavailable"


def test_missing_share_count_falls_back_to_market_cap_over_price(monkeypatch):
    r = _dcf(
        monkeypatch,
        {"sharesOutstanding": None, "marketCap": 5_000_000, "currentPrice": 50},
    )
    assert (
        r["shares"] == pytest.approx(100_000)
        and r["shares_source"] == "market_cap / price"
    )


def _row(r, year):
    return next(x for x in r["rows"] if x["year"] == year)


def test_zero_tax_year_is_not_taxed_at_25(monkeypatch):
    data = mock_dcf_data()
    data["ebit"]["2025"], data["da"]["2025"], data["capex"]["2025"] = 900, 180, 270
    data["tax"]["2025"], data["pretax"]["2025"] = 0, 900
    r = _dcf(monkeypatch, data=data)
    assert _row(r, "2025")["fcf"] == pytest.approx(810, abs=1)


def test_loss_year_gets_no_tax_credit(monkeypatch):
    data = mock_dcf_data()
    data["ebit"]["2025"], data["da"]["2025"], data["capex"]["2025"] = -500, 0, 0
    data["tax"]["2025"], data["pretax"]["2025"] = -105, -500
    r = _dcf(monkeypatch, data=data)
    assert _row(r, "2025")["fcf"] == pytest.approx(-500, abs=1)


def test_missing_tax_field_uses_25_pct(monkeypatch):
    data = mock_dcf_data()
    data["ebit"]["2025"], data["da"]["2025"], data["capex"]["2025"] = 1000, 0, 0
    data["tax"]["2025"] = None
    r = _dcf(monkeypatch, data=data)
    assert _row(r, "2025")["fcf"] == pytest.approx(750, abs=1)


# ── #19 sensitivity grid centre ──────────────────────────────────────────────
def test_sensitivity_centre_equals_headline(client):
    body = {
        "shares": 1000,
        "net_debt": 500,
        "current_price": 20,
        "last_revenue": 10000,
        "assumptions": {"wacc": 9.37, "terminal_growth": 2.5, "ebit_margin": 20},
    }
    r = client.post("/api/dcf/calculate", json=body).json()
    assert r["sensitivity"][2]["values"][2] == r["intrinsic_value"]


# ── #15 signals market weights ───────────────────────────────────────────────
def test_signals_weights_are_market_weights():
    from backend import signals_api as sa

    t = [
        {
            "id": "1",
            "date": "2026-01-01",
            "ticker": "A",
            "action": "BUY",
            "quantity": 10,
            "fill_price": 10,
        },
        {
            "id": "2",
            "date": "2026-01-01",
            "ticker": "B",
            "action": "BUY",
            "quantity": 10,
            "fill_price": 10,
        },
    ]
    L = pe.run_ledger(t, 1000)
    h = pe.build_holdings(L, {"A": 30.0, "B": 10.0}, {}, {}, {})
    w = sa.market_weights(h)
    assert w["A"] == pytest.approx(0.75) and w["B"] == pytest.approx(0.25)


def test_signals_weight_unavailable_without_price():
    from backend import signals_api as sa

    t = [
        {
            "id": "1",
            "date": "2026-01-01",
            "ticker": "A",
            "action": "BUY",
            "quantity": 10,
            "fill_price": 10,
        },
        {
            "id": "2",
            "date": "2026-01-01",
            "ticker": "B",
            "action": "BUY",
            "quantity": 10,
            "fill_price": 10,
        },
    ]
    L = pe.run_ledger(t, 1000)
    h = pe.build_holdings(L, {"A": 30.0}, {}, {}, {})
    w = sa.market_weights(h)
    assert w["A"] == pytest.approx(1.0) and w["B"] is None


# ── #22 alerts ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "cond,thr,quote,state",
    [
        ("above", 100, {"price": 101, "change_pct": 1}, "triggered"),
        ("above", 100, {"price": 99, "change_pct": 1}, "armed"),
        ("below", 100, {"price": 99, "change_pct": 1}, "triggered"),
        ("below", 100, {"price": 101, "change_pct": 1}, "armed"),
        ("change_pct_above", 2, {"price": 50, "change_pct": -3}, "triggered"),
        ("change_pct_above", 2, {"price": 50, "change_pct": 1}, "armed"),
        ("change_pct_above", 2, {"price": 50, "change_pct": None}, "error"),
        ("above", 100, {"price": None}, "error"),
        ("above", 100, None, "error"),
    ],
)
def test_alert_evaluation(cond, thr, quote, state):
    assert (
        main.evaluate_alert({"condition": cond, "threshold": thr}, quote)["state"]
        == state
    )


def test_alert_check_endpoint_reports_state(local_client, monkeypatch, tmp_path):
    client = local_client

    db = tmp_path / "t.db"
    monkeypatch.setattr(main, "DB_PATH", db)
    monkeypatch.setattr(main, "ALERT_LOG", tmp_path / "alerts.log")
    monkeypatch.setattr(main, "ALERT_STATE", {})
    main.init_db()
    quotes = {"AAA": {"price": 120.0, "change_pct": 1.0}}

    def fq(t):
        if t not in quotes:
            raise RuntimeError("no data")
        return quotes[t]

    monkeypatch.setattr(main, "fetch_quote", fq)
    assert (
        client.post("/api/alerts?ticker=aaa&condition=above&threshold=100").status_code
        == 200
    )
    assert (
        client.post("/api/alerts?ticker=zzz&condition=below&threshold=5").status_code
        == 200
    )
    r = client.post("/api/alerts/check").json()
    states = {a["ticker"]: a["state"] for a in r["alerts"]}
    assert states == {"AAA": "triggered", "ZZZ": "error"}
    assert [a["ticker"] for a in r["triggered"]] == ["AAA"]
    listed = {a["ticker"]: a for a in client.get("/api/alerts").json()["alerts"]}
    assert (
        listed["AAA"]["state"] == "triggered" and listed["AAA"]["last_price"] == 120.0
    )
    assert (tmp_path / "alerts.log").read_text().count("ALERT [AAA]") == 1
    client.post("/api/alerts/check")  # still triggered: not logged twice
    assert (tmp_path / "alerts.log").read_text().count("ALERT [AAA]") == 1


# ── #32 legacy portfolio routes are gone ─────────────────────────────────────
def test_legacy_portfolio_routes_removed(local_client):
    client = local_client
    assert client.get("/api/portfolio").status_code == 404
    assert client.post("/api/portfolio?ticker=X&shares=1&avg_cost=1").status_code in (
        404,
        405,
    )
    assert client.delete("/api/portfolio/1").status_code in (404, 405)
    assert (
        "/api/pf/overview" in main.app.openapi()["paths"]
    )  # the v2 tool is still routed


# ── #24 trade currency ───────────────────────────────────────────────────────
@pytest.fixture
def cad_state(monkeypatch):
    state = {
        "trades": [],
        "config": {"initial_capital": 10000, "inception": "2026-09-01"},
        "symbols": {"RY": {"yahoo": "RY.TO", "ccy": "CAD"}},
        "groups": {},
    }
    saved = {}
    fx = pd.Series(
        [0.70, 0.72, 0.73],
        index=pd.to_datetime(["2026-10-01", "2026-10-02", "2026-10-05"]),
    )
    usd_close = pd.Series(
        [140.0, 144.0, 146.0], index=fx.index
    )  # RY.TO converted to USD
    monkeypatch.setattr(pa, "load", lambda: state)
    monkeypatch.setattr(pa, "save", lambda s: saved.update(s))
    monkeypatch.setattr(
        pa,
        "market",
        lambda st, tks, start: {
            "close": pd.DataFrame({"RY": usd_close}),
            "bench": {},
            "fx": 0.73,
            "fx_series": fx,
        },
    )
    return state


def test_cad_fill_is_converted_at_trade_date_rate(cad_state):
    out = pa.add_trade(
        pa.TradeIn(
            date="2026-10-02", ticker="RY", action="BUY", quantity=10, fill_price=200.0
        )
    )
    t = out["trade"]
    assert t["currency"] == "CAD" and t["fill_price"] == 200.0 and t["fx_usd"] == 0.72
    assert t["fill_price_usd"] == pytest.approx(144.0)
    L = pe.run_ledger([t], 10000)
    assert L["positions"]["RY"][1] == pytest.approx(1440.0)  # cost basis in USD
    h = pe.build_holdings(L, {"RY": 146.0}, {}, {}, {})  # USD market price
    assert h[0]["unrealized"] == pytest.approx(
        20.0
    )  # (146 - 144) x 10, not (146 - 200) x 10


def test_market_priced_cad_trade_records_local_and_usd(cad_state):
    t = pa.add_trade(
        pa.TradeIn(date="2026-10-04", ticker="RY", action="BUY", quantity=1)
    )["trade"]
    assert t["fill_price_usd"] == pytest.approx(144.0) and t[
        "fill_price"
    ] == pytest.approx(144.0 / 0.72)
    assert t["price_source"] == "market"


def test_explicit_usd_override_on_cad_listing(cad_state):
    t = pa.add_trade(
        pa.TradeIn(
            date="2026-10-02",
            ticker="RY",
            action="BUY",
            quantity=1,
            fill_price=150.0,
            currency="USD",
        )
    )["trade"]
    assert (
        t["currency"] == "USD" and t["fill_price_usd"] == 150.0 and t["fx_usd"] == 1.0
    )


def test_unrecorded_currency_is_flagged_not_migrated(cad_state):
    cad_state["trades"].append(
        {
            "id": "T001",
            "date": "2026-10-02",
            "ticker": "RY",
            "action": "BUY",
            "quantity": 1,
            "fill_price": 202.0,
        }
    )
    assert [x["id"] for x in pa.unconfirmed_currency(cad_state)] == ["T001"]
    L = pe.run_ledger(cad_state["trades"], 10000)
    assert (
        L["rows"][0]["fill_price"] == 202.0
    )  # still read as USD until the owner confirms
    out = pa.set_trade_currency("T001", pa.CurrencyIn(currency="CAD"))
    assert (
        out["trade"]["fill_price_usd"] == pytest.approx(202.0 * 0.72)
        and out["trade"]["fill_price"] == 202.0
    )
    assert pa.unconfirmed_currency(cad_state) == []


def test_sec_user_agent_from_env_then_file(monkeypatch, tmp_path):
    f = tmp_path / "sec_user_agent"
    monkeypatch.setattr(main, "SEC_UA_FILE", f)
    monkeypatch.delenv("ND_SEC_USER_AGENT", raising=False)
    assert "@" not in main._sec_user_agent()  # generic, never a personal default
    f.write_text("Research Desk desk@example.org\n")
    assert main._sec_user_agent() == "Research Desk desk@example.org"
    monkeypatch.setenv("ND_SEC_USER_AGENT", "Env Name env@example.org")
    assert main._sec_user_agent() == "Env Name env@example.org"
    # standard name wins over the legacy one (DG-10)
    monkeypatch.setenv("SEC_USER_AGENT", "Std Name std@example.org")
    assert main._sec_user_agent() == "Std Name std@example.org"
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
