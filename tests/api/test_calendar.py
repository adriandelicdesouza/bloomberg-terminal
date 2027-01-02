"""DB-backed route tests for GET /api/markets/calendar (#775)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.api.db.models_econ import FomcProbability, PredMarket
from app.api.db.models_market import VolSurface, VolSurfaceInput
from app.api.db.models_pf import Account, CorporateAction, Lot, Trade, WatchlistItem
from app.api.db.models_source import Filing, ReportedFact
from tests.api.conftest import add_close, add_contract, add_stock, needs_db

_TZ = ZoneInfo("America/Toronto")


def _today() -> dt.date:
    return dt.datetime.now(_TZ).date()


@needs_db
def test_calendar_empty_tables_graceful_reasons(client):
    r = client.get("/api/markets/calendar?scope=all&window=30d")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["events"] == []
    cats = {c["category"]: c for c in body["categories"]}
    assert set(cats) == {"option_expiry", "fomc", "pred", "dividend", "filing"}
    assert cats["fomc"]["status"] == "unavailable"
    assert "no FOMC probabilities" in cats["fomc"]["reason"]
    assert cats["pred"]["status"] == "unavailable"
    assert cats["filing"]["status"] == "unavailable"
    assert cats["dividend"]["status"] == "unavailable"


@needs_db
def test_calendar_aggregates_all_categories_scopes_windows_and_flags(
    client, session_factory
):
    today = _today()
    with session_factory() as s:
        acct = Account(name="MAIN", base_currency="USD", is_active=True)
        s.add(acct)
        s.flush()

        # Portfolio equity + held option near expiry (pin + ITM/auto-exercise)
        aapl = add_stock(s, "AAPL_CAL")
        add_close(s, aapl, today - dt.timedelta(days=1), "100.50")
        oc_held = add_contract(s, aapl, "100", "C", today + dt.timedelta(days=5))
        t_opt = Trade(
            account_id=acct.id,
            instrument_id=oc_held.instrument_id,
            side="buy",
            quantity=Decimal("2"),
            price=Decimal("2.50"),
            currency="USD",
            trade_date=today - dt.timedelta(days=10),
        )
        s.add(t_opt)
        s.flush()
        s.add(
            Lot(
                account_id=acct.id,
                instrument_id=oc_held.instrument_id,
                direction="long",
                opening_trade_id=t_opt.id,
                opened_at=dt.datetime.now(dt.UTC) - dt.timedelta(days=10),
                open_quantity=Decimal("2"),
                closed_quantity=Decimal("0"),
                currency="USD",
                cost_per_unit=Decimal("2.50"),
                cost_per_unit_usd=Decimal("2.50"),
            )
        )

        # Held equity + corporate action ex-div in 15d + surface schedule in 20d.
        t_eq = Trade(
            account_id=acct.id,
            instrument_id=aapl.id,
            side="buy",
            quantity=Decimal("10"),
            price=Decimal("99"),
            currency="USD",
            trade_date=today - dt.timedelta(days=20),
        )
        s.add(t_eq)
        s.flush()
        s.add(
            Lot(
                account_id=acct.id,
                instrument_id=aapl.id,
                direction="long",
                opening_trade_id=t_eq.id,
                opened_at=dt.datetime.now(dt.UTC) - dt.timedelta(days=20),
                open_quantity=Decimal("10"),
                closed_quantity=Decimal("0"),
                currency="USD",
                cost_per_unit=Decimal("99"),
                cost_per_unit_usd=Decimal("99"),
            )
        )
        s.add(
            CorporateAction(
                instrument_id=aapl.id,
                kind="cash_dividend",
                ex_date=today + dt.timedelta(days=15),
                pay_date=today + dt.timedelta(days=25),
                amount=Decimal("0.25"),
                currency="USD",
                source="sec-ca",
            )
        )
        surf = VolSurface(
            underlying_id=aapl.id,
            as_of_ts=dt.datetime.now(dt.UTC),
            model="svi",
            params={"slices": []},
            inputs_hash="a" * 64,
            source="surface-fit",
        )
        s.add(surf)
        s.flush()
        s.add(
            VolSurfaceInput(
                surface_id=surf.id,
                expiry=today + dt.timedelta(days=45),
                forward=Decimal("101"),
                strikes=[Decimal("100")],
                expiry_years=Decimal("0.12"),
                dividend_schedule=[
                    {
                        "ex_date": (today + dt.timedelta(days=15)).isoformat(),
                        "amount": "0.25",
                        "kind": "cash",
                        "source": "dup-ca",
                    },
                    {
                        "ex_date": (today + dt.timedelta(days=20)).isoformat(),
                        "amount": "0.25",
                        "kind": "cash",
                        "source": "surf-div",
                    },
                ],
                source="surface-fit",
            )
        )

        # Watchlist underlying with option expiry at +45d (only in 90d window)
        msft = add_stock(s, "MSFT_CAL")
        s.add(WatchlistItem(instrument_id=msft.id))
        add_contract(s, msft, "400", "P", today + dt.timedelta(days=45))

        # Recent filing with material restatement (#748) for AAPL
        f_old = Filing(
            cik="0000320193",
            accession="0000320193-26-000001",
            form="10-Q",
            filed_date=today - dt.timedelta(days=92),
            period_end=today - dt.timedelta(days=110),
            url="https://sec.gov/1",
            instrument_id=aapl.id,
            source="sec-edgar",
        )
        f_new = Filing(
            cik="0000320193",
            accession="0000320193-27-000002",
            form="10-Q",
            filed_date=today - dt.timedelta(days=2),
            period_end=today - dt.timedelta(days=20),
            url="https://sec.gov/2",
            instrument_id=aapl.id,
            source="sec-edgar",
        )
        # Watchlist filings that project an estimated next filing at ~today+20d
        f_msft_1 = Filing(
            cik="0000789019",
            accession="0000789019-26-000001",
            form="10-Q",
            filed_date=today - dt.timedelta(days=160),
            url="https://sec.gov/3",
            instrument_id=msft.id,
            source="sec-edgar",
        )
        f_msft_2 = Filing(
            cik="0000789019",
            accession="0000789019-26-000002",
            form="10-Q",
            filed_date=today - dt.timedelta(days=70),
            url="https://sec.gov/4",
            instrument_id=msft.id,
            source="sec-edgar",
        )
        s.add_all([f_old, f_new, f_msft_1, f_msft_2])
        s.flush()
        s.add_all(
            [
                ReportedFact(
                    filing_id=f_old.id,
                    taxonomy="us-gaap",
                    tag="Revenues",
                    unit="USD",
                    period_start=today - dt.timedelta(days=200),
                    period_end=today - dt.timedelta(days=110),
                    value=Decimal("1000"),
                    source="sec-companyfacts",
                ),
                ReportedFact(
                    filing_id=f_new.id,
                    taxonomy="us-gaap",
                    tag="Revenues",
                    unit="USD",
                    period_start=today - dt.timedelta(days=200),
                    period_end=today - dt.timedelta(days=110),
                    value=Decimal("1200"),
                    source="sec-companyfacts",
                ),
            ]
        )

        # Macro: FOMC with venue GAP (>5 pts) at +10d and Prediction Market close at +4d
        now_utc = dt.datetime.now(dt.UTC)
        fomc_d = today + dt.timedelta(days=10)
        s.add_all(
            [
                FomcProbability(
                    meeting_date=fomc_d,
                    ts=now_utc,
                    p_cut=Decimal("0.40"),
                    p_hold=Decimal("0.55"),
                    p_hike=Decimal("0.05"),
                    implied_rate=Decimal("4.10"),
                    source="kalshi",
                ),
                FomcProbability(
                    meeting_date=fomc_d,
                    ts=now_utc,
                    p_cut=Decimal("0.20"),
                    p_hold=Decimal("0.75"),
                    p_hike=Decimal("0.05"),
                    implied_rate=Decimal("4.20"),
                    source="polymarket",
                ),
                PredMarket(
                    venue="kalshi",
                    market_id="KX-TEST-1",
                    event="FED",
                    title="Fed cut in Jan?",
                    close_time=dt.datetime.combine(
                        today + dt.timedelta(days=4),
                        dt.time(16, 0),
                        tzinfo=_TZ,
                    ),
                    linked_code="WIRP",
                    source="kalshi",
                ),
            ]
        )
        s.commit()

    # 1. All scope, 30d window
    r30 = client.get("/api/markets/calendar?scope=all&window=30d")
    assert r30.status_code == 200
    b30 = r30.json()
    events = b30["events"]
    dates = [e["event_date"] for e in events]
    assert dates == sorted(dates)

    by_cat = {e["category"]: [] for e in events}
    for e in events:
        by_cat[e["category"]].append(e)

    # Option expiry: held ITM/pin-risk/auto-exercise surfaced
    assert len(by_cat["option_expiry"]) == 1
    opt_ev = by_cat["option_expiry"][0]
    assert opt_ev["confidence"] == "confirmed"
    assert "ITM" in opt_ev["flags"]
    assert "PIN_RISK" in opt_ev["flags"]
    assert "AUTO_EXERCISE" in opt_ev["flags"]
    assert opt_ev["target_command"] == "AAPL_CAL OPT"

    # FOMC with GAP flag
    assert len(by_cat["fomc"]) == 1
    assert "GAP" in by_cat["fomc"][0]["flags"]
    assert by_cat["fomc"][0]["target_command"] == "WIRP"

    # Prediction close
    assert len(by_cat["pred"]) == 1
    assert by_cat["pred"][0]["linked_code"] == "WIRP"
    assert by_cat["pred"][0]["target_command"] == "PRED"

    # Dividends: corporate action + surface schedule deduplicated (2 events, not 3)
    assert len(by_cat["dividend"]) == 2

    # Filings: recent AAPL 10-Q with RESTATEMENT + estimated MSFT next filing at +20d
    filings = by_cat["filing"]
    aapl_fil = [f for f in filings if f["symbol"] == "AAPL_CAL"][0]
    assert aapl_fil["confidence"] == "confirmed"
    assert "RESTATEMENT" in aapl_fil["flags"]
    assert aapl_fil["target_command"] == "AAPL_CAL FILINGS"

    msft_est = [f for f in filings if f["symbol"] == "MSFT_CAL"][0]
    assert msft_est["confidence"] == "estimated"
    assert "ESTIMATED" in msft_est["flags"]
    assert msft_est["days_to_event"] == 20

    # 2. Scope filtering: port excludes macro/wl, wl includes MSFT 90d expiry
    r_macro = client.get("/api/markets/calendar?scope=macro&window=30d").json()
    assert {e["category"] for e in r_macro["events"]} == {"fomc", "pred"}

    r_port = client.get("/api/markets/calendar?scope=port&window=7d").json()
    assert {e["category"] for e in r_port["events"]} == {"option_expiry", "filing"}

    r_wl_90 = client.get("/api/markets/calendar?scope=wl&window=90d").json()
    assert any(
        e["category"] == "option_expiry" and e["symbol"] == "MSFT_CAL"
        for e in r_wl_90["events"]
    )
