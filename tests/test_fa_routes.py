"""Security FA and ownership routes (#216): ok, unavailable and empty per route.

Route tests need a disposable Postgres 17 database in PF_TEST_DATABASE_URL.
The companyfacts fixture is the committed hand-written EDGAR-shaped file, which
the fixture README says is illustrative, not a recorded filing.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from platform_data.adapters.sec import parse_companyfacts

from app.api.main import create_app

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")


# session_factory below is module-scoped and seeds once, so no per-test reset here.


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "packages/data/tests/adapters/fixtures/sec/companyfacts_aapl.json"
LAN = ("192.168.2.40", 50000)
TOKEN = "test-token-0123456789"
UA = "bbt-route-tests contact@mailbox.net"

needs_db = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("TERMINAL_API_TOKEN", TOKEN)
    monkeypatch.setenv("SEC_USER_AGENT", UA)
    monkeypatch.delenv("TERMINAL_TRUST_CF_ACCESS", raising=False)
    monkeypatch.delenv("TERMINAL_TRUST_LAN", raising=False)
    # Seeded rows are the only data these tests use: never load from SEC here.
    from app.worker import ondemand

    monkeypatch.setattr(
        ondemand,
        "ensure",
        lambda section, instrument_id: ondemand.Loaded(section, True),
    )


def _reset_and_migrate(url: str) -> None:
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


NOW = dt.datetime(2026, 12, 6, 12, 0, tzinfo=dt.UTC)


@pytest.fixture(scope="module")
def session_factory():
    if not DB_URL:
        pytest.skip("set PF_TEST_DATABASE_URL to a disposable Postgres 17 database")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    _reset_and_migrate(DB_URL)
    eng = create_engine(DB_URL)
    factory = sessionmaker(bind=eng, expire_on_commit=False)
    _seed(factory)
    yield factory
    eng.dispose()
    _reset_and_migrate(DB_URL)


def _seed(factory) -> None:
    from platform_data.sec_store import PROVIDER_ID, store_companyfacts
    from sqlalchemy import text

    from app.api.db.models_ref import Currency, Instrument, InstrumentIdentifier
    from app.api.db.models_source import (
        Filing,
        Holding13F,
        InsiderTx,
        Provider,
        ShortInterest,
    )

    with factory() as s:
        s.merge(Currency(code="USD", name="US Dollar", minor_units=2, source="test"))
        s.flush()
        s.add(Provider(code=PROVIDER_ID, name="SEC", kind="official", enabled=True))
        s.flush()

        def inst(symbol: str) -> int:
            i = Instrument(
                kind="equity",
                display_symbol=symbol,
                name=f"{symbol} test",
                native_currency="USD",
                is_active=True,
                source="test",
                retrieved_at=NOW,
            )
            s.add(i)
            s.flush()
            return i.id

        def ident(iid: int, scheme: str, value: str) -> None:
            s.add(
                InstrumentIdentifier(
                    instrument_id=iid,
                    scheme=scheme,
                    value=value,
                    valid_from=dt.date(2020, 1, 1),
                    source="test",
                    retrieved_at=NOW,
                )
            )

        # ACME: the recorded-shape companyfacts fixture, CIK 320193 and a CUSIP.
        acme = inst("ACME")
        ident(acme, "cik", "0000320193")
        ident(acme, "cusip", "037833100")
        # FOREIGN: only 20-F filings, so the non-US rule applies.
        foreign = inst("FORN")
        ident(foreign, "cik", "0001234567")
        # BARE: an instrument with no CIK at all.
        inst("BARE")
        # EMPTY: a CIK with no facts, filings or holdings stored.
        empty = inst("EMPT")
        ident(empty, "cik", "0009999999")
        ident(empty, "cusip", "999999999")

        s.add(
            Filing(
                cik="0001234567",
                accession="0001234567-26-000001",
                form="20-F",
                filed_date=dt.date(2026, 3, 1),
                url="https://www.sec.gov/Archives/edgar/data/1234567/x.htm",
                source="test",
                retrieved_at=NOW,
            )
        )
        s.commit()

        payload = FIXTURE.read_bytes()
        cik, facts = parse_companyfacts(payload)
        raw = s.connection().connection.dbapi_connection
        store_companyfacts(raw, cik, facts, NOW)
        raw.commit()

        filing = s.query(Filing).filter_by(accession="0000320193-25-000079").one()
        # Income and cash flow facts the fixture does not carry, for ratio and FCF
        # tests.
        s.execute(
            text(
                "INSERT INTO source.reported_facts (filing_id, taxonomy, tag, unit, "
                "period_start,"
                " period_end, fiscal_year, fiscal_period, value, source, retrieved_at) "
                "VALUES"
                " "
                "(:f,'us-gaap','NetIncomeLoss','USD','2024-09-29','2025-09-27',2025,'FY',"
                "  '93736000000', 'test', :r),"
                " "
                "(:f,'us-gaap','NetCashProvidedByUsedInOperatingActivities','USD','2024-09-29',"
                "  '2025-09-27',2025,'FY','111482000000','test', :r),"
                " "
                "(:f,'us-gaap','PaymentsToAcquirePropertyPlantAndEquipment','USD','2024-09-29',"
                "  '2025-09-27',2025,'FY','12715000000','test', :r),"
                " (:f,'us-gaap','StockholdersEquity','USD',NULL,'2025-09-27',2025,'FY',"
                "  '56950000000','test', :r),"
                " (:f,'us-gaap','Liabilities','USD',NULL,'2025-09-27',2025,'FY',"
                "  '285508000000','test', :r)"
            ),
            {"f": filing.id, "r": NOW},
        )

        s.add_all(
            [
                Filing(
                    cik="0000320193",
                    accession="0000320193-26-000001",
                    form="10-Q",
                    filed_date=dt.date(2026, 8, 1),
                    url="https://www.sec.gov/Archives/edgar/data/320193/q.htm",
                    source="test",
                    retrieved_at=NOW,
                ),
            ]
        )
        s.flush()
        s.add_all(
            [
                Holding13F(
                    filer_cik="0000111111",
                    filer_name="Alpha Capital",
                    period_end=dt.date(2026, 9, 30),
                    cusip="037833100",
                    shares=Decimal("1000000"),
                    value=Decimal("250000000.00"),
                    source="test",
                    retrieved_at=NOW,
                ),
                Holding13F(
                    filer_cik="0000222222",
                    filer_name="Beta Fund",
                    period_end=dt.date(2026, 6, 30),
                    cusip="037833100",
                    shares=Decimal("500000"),
                    value=Decimal("100000000.00"),
                    source="test",
                    retrieved_at=NOW,
                ),
                Holding13F(
                    filer_cik="0000222222",
                    filer_name="Beta Fund",
                    period_end=dt.date(2026, 9, 30),
                    cusip="037833100",
                    shares=Decimal("600000"),
                    value=Decimal("120000000.00"),
                    source="test",
                    retrieved_at=NOW,
                ),
            ]
        )
        today = dt.date.today()
        s.add_all(
            [
                InsiderTx(
                    accession="0000320193-26-000001",
                    line=1,
                    filer_cik="0000333333",
                    filer_name="Gamma Officer",
                    issuer_cik="0000320193",
                    tx_date=today - dt.timedelta(days=10),
                    code="S",
                    shares=Decimal("5000"),
                    price=Decimal("201.25"),
                    acquired_disposed="D",
                    owned_after=Decimal("120000"),
                    source="test",
                    retrieved_at=NOW,
                ),
                InsiderTx(
                    accession="0000320193-26-000001",
                    line=2,
                    filer_cik="0000333333",
                    filer_name="Gamma Officer",
                    issuer_cik="0000320193",
                    tx_date=today - dt.timedelta(days=400),
                    code="P",
                    shares=Decimal("100"),
                    price=None,
                    acquired_disposed="A",
                    owned_after=None,
                    source="test",
                    retrieved_at=NOW,
                ),
            ]
        )
        s.add_all(
            [
                ShortInterest(
                    instrument_id=acme,
                    settlement_date=dt.date(2026, 11, 30),
                    short_interest=Decimal("15000000"),
                    days_to_cover=Decimal("2.5000"),
                    source="test",
                    retrieved_at=NOW,
                ),
                ShortInterest(
                    instrument_id=foreign,
                    settlement_date=dt.date(2026, 11, 30),
                    short_interest=Decimal("1000"),
                    days_to_cover=Decimal("1.0000"),
                    source="FINRA",
                    retrieved_at=NOW,
                ),
            ]
        )
        s.commit()
        _seed_restatements(s, inst, ident)
        s.commit()


def _seed_restatements(s, inst, ident) -> None:
    """RSTD: a 10-K later revised by a 10-K/A. CLEN: one filing, nothing revised."""
    from app.api.db.models_source import Filing, ReportedFact

    def filing(cik: str, acc: str, form: str, filed: dt.date) -> Filing:
        f = Filing(
            cik=cik,
            accession=acc,
            form=form,
            filed_date=filed,
            url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}.htm",
            source="test",
            retrieved_at=NOW,
        )
        s.add(f)
        s.flush()
        return f

    def fact(f: Filing, tag: str, value: str, start: dt.date | None) -> None:
        s.add(
            ReportedFact(
                filing_id=f.id,
                taxonomy="us-gaap",
                tag=tag,
                unit="USD",
                period_start=start,
                period_end=dt.date(2024, 12, 31),
                fiscal_year=2024,
                fiscal_period="FY",
                value=Decimal(value),
                source="test",
                retrieved_at=NOW,
            )
        )

    ident(inst("RSTD"), "cik", "0000555555")
    ident(inst("CLEN"), "cik", "0000666666")
    start = dt.date(2024, 1, 1)
    f1 = filing("0000555555", "0000555555-25-000001", "10-K", dt.date(2025, 2, 1))
    f2 = filing("0000555555", "0000555555-25-000002", "10-K/A", dt.date(2025, 6, 1))
    fact(f1, "Revenues", "1000", start)
    fact(f2, "Revenues", "1200", start)
    fact(f1, "NetIncomeLoss", "-50", start)
    fact(f2, "NetIncomeLoss", "20", start)
    fact(f1, "Liabilities", "5000", None)
    fact(f2, "Liabilities", "5010", None)
    f3 = filing("0000666666", "0000666666-25-000001", "10-K", dt.date(2025, 2, 1))
    fact(f3, "Revenues", "700", start)


@pytest.fixture
def client(session_factory):
    return TestClient(create_app(session_factory=session_factory), client=LAN)


def _id(client: TestClient, symbol: str) -> int:
    # Instrument ids are assigned at seed time; look them up by display symbol.
    items = client.get("/api/instruments", params={"q": symbol}).json()["items"]
    return next(i["id"] for i in items if i["display_symbol"] == symbol)


def _line(body: dict, key: str) -> dict:
    return next(line for line in body["lines"] if line["key"] == key)


# ------------------------------------------------------------- statements
@needs_db
def test_statements_ok_with_links_and_derived_fcf(client):
    acme = _id(client, "ACME")
    r = client.get(
        f"/api/fa/{acme}/statements", params={"period": "annual", "years": 5}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["periods"] == ["2025-09-27"]
    revenue = _line(body, "revenue")["cells"]["2025-09-27"]
    assert revenue["status"] == "ok"
    assert Decimal(revenue["value"]) == Decimal("416161000000")
    assert revenue["tag"] == "us-gaap:Revenues"
    assert revenue["accession"] == "0000320193-25-000079"
    assert revenue["filing_url"].endswith("000032019325000079/")
    fcf = _line(body, "free_cash_flow")["cells"]["2025-09-27"]
    assert fcf["status"] == "ok"
    assert Decimal(fcf["value"]) == Decimal(111482000000 - 12715000000)
    assert "PaymentsToAcquirePropertyPlantAndEquipment" in fcf["derived"]
    assert fcf["accession"] == "0000320193-25-000079"
    # A line the fixture does not carry is unavailable with a reason, not zero.
    gross = _line(body, "gross_profit")["cells"]["2025-09-27"]
    assert gross["status"] == "unavailable"


@needs_db
def test_statements_unavailable_without_sec_user_agent(client, monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    monkeypatch.setenv("PLATFORM_SECRETS_DIR", "/nonexistent-secrets-dir-for-test")
    acme = _id(client, "ACME")
    body = client.get(f"/api/fa/{acme}/statements").json()
    assert body["status"] == "unavailable"
    assert "SEC User-Agent" in body["reason"]
    assert body["lines"] == []


@needs_db
def test_statements_non_us_filer(client):
    forn = _id(client, "FORN")
    body = client.get(f"/api/fa/{forn}/statements").json()
    assert body["status"] == "unavailable"
    assert body["reason"] == "non_us_filer"
    assert body["flags"] == ["non_us_filer"]


@needs_db
def test_statements_empty_when_no_cik_or_facts(client):
    bare = _id(client, "BARE")
    body = client.get(f"/api/fa/{bare}/statements").json()
    assert body["status"] == "unavailable"
    # No stored CIK: the reason says the CIK lookup could not find it.
    assert "SEC ticker list" in body["reason"] or "CIK" in body["reason"]
    empt = _id(client, "EMPT")
    body = client.get(f"/api/fa/{empt}/statements").json()
    assert body["status"] == "unavailable"
    assert body["periods"] == []


@needs_db
def test_statements_unknown_instrument_is_404(client):
    assert client.get("/api/fa/999999/statements").status_code == 404


@needs_db
def test_statements_rejects_bad_period(client):
    acme = _id(client, "ACME")
    assert (
        client.get(
            f"/api/fa/{acme}/statements", params={"period": "monthly"}
        ).status_code
        == 422
    )


# ----------------------------------------------------------------- ratios
@needs_db
def test_ratios_ok_and_unavailable_inputs(client):
    acme = _id(client, "ACME")
    body = client.get(f"/api/fa/{acme}/ratios").json()
    assert body["status"] == "ok"
    rows = {r["key"]: r for r in body["rows"]}
    net = rows["net_margin"]["value"]
    assert net["status"] == "ok"
    expected = (Decimal("93736000000") / Decimal("416161000000") * 100).quantize(
        Decimal("0.0001")
    )
    assert net["value"] == str(expected)
    assert rows["debt_to_equity"]["value"]["status"] == "ok"
    assert rows["gross_margin"]["value"]["status"] == "unavailable"
    assert "GrossProfit" not in rows["gross_margin"]["value"]["reason"]


@needs_db
def test_ratios_non_us_and_empty(client):
    forn = _id(client, "FORN")
    body = client.get(f"/api/fa/{forn}/ratios").json()
    assert body["status"] == "unavailable" and body["reason"] == "non_us_filer"
    empt = _id(client, "EMPT")
    body = client.get(f"/api/fa/{empt}/ratios").json()
    assert body["status"] == "unavailable" and body["rows"] == []


# ------------------------------------------------------- ownership summary
@needs_db
def test_ownership_summary_ok(client):
    acme = _id(client, "ACME")
    body = client.get(f"/api/fa/{acme}/ownership/summary").json()
    assert body["status"] == "ok"
    rows = {r["key"]: r for r in body["rows"]}
    assert Decimal(rows["shares_outstanding"]["value"]["value"]) == Decimal(
        "14776353000"
    )
    # Latest 13F per filer: Alpha 1,000,000 + Beta 600,000 (its September row).
    assert Decimal(rows["institutional_shares"]["value"]["value"]) == Decimal("1600000")
    assert rows["institutional_pct"]["value"]["status"] == "ok"
    assert rows["insider_shares"]["value"]["status"] == "unavailable"


@needs_db
def test_ownership_summary_unavailable_without_cik(client):
    bare = _id(client, "BARE")
    body = client.get(f"/api/fa/{bare}/ownership/summary").json()
    assert body["status"] == "unavailable"
    assert body["rows"] == []


@needs_db
def test_ownership_summary_empty_holdings(client):
    empt = _id(client, "EMPT")
    body = client.get(f"/api/fa/{empt}/ownership/summary").json()
    rows = {r["key"]: r for r in body["rows"]}
    assert rows["institutional_shares"]["value"]["status"] == "unavailable"
    assert "13F" in rows["institutional_shares"]["value"]["reason"]


# ----------------------------------------------------------------- holders
@needs_db
def test_holders_ok_for_quarter(client):
    acme = _id(client, "ACME")
    body = client.get(
        f"/api/fa/{acme}/holders", params={"quarter": "2026Q3", "limit": 25}
    ).json()
    assert body["status"] == "ok"
    assert body["quarter"] == "2026Q3"
    names = [r["filer_name"]["value"] for r in body["rows"]]
    assert names == ["Alpha Capital", "Beta Fund"]
    beta = body["rows"][1]
    # Beta went from 500,000 in 2026Q2 to 600,000 in 2026Q3.
    assert Decimal(beta["chg_shares"]["value"]) == Decimal("100000")
    assert beta["chg_pct"]["value"] == "20.0000"
    assert beta["filing_url"] is None
    assert beta["filed_at"]["status"] == "unavailable"


@needs_db
def test_holders_defaults_to_latest_quarter(client):
    acme = _id(client, "ACME")
    body = client.get(f"/api/fa/{acme}/holders").json()
    assert body["status"] == "ok"
    assert body["quarter"] == "2026Q3"


@needs_db
def test_holders_empty_and_bad_input(client):
    empt = _id(client, "EMPT")
    body = client.get(f"/api/fa/{empt}/holders").json()
    assert body["status"] == "unavailable"
    assert body["rows"] == []
    acme = _id(client, "ACME")
    empty_q = client.get(f"/api/fa/{acme}/holders", params={"quarter": "2019Q1"}).json()
    assert empty_q["status"] == "unavailable"
    assert (
        client.get(f"/api/fa/{acme}/holders", params={"quarter": "2026Q5"}).status_code
        == 422
    )


# ---------------------------------------------------------------- insiders
@needs_db
def test_insiders_ok_window_and_kind(client):
    acme = _id(client, "ACME")
    body = client.get(
        f"/api/fa/{acme}/insiders", params={"lookback": "6M", "kind": "all"}
    ).json()
    assert body["status"] == "ok"
    assert len(body["rows"]) == 1  # the 400-day-old purchase is outside six months
    row = body["rows"][0]
    assert row["code"]["value"] == "S"
    assert Decimal(row["price"]["value"]) == Decimal("201.25")
    assert row["role"]["status"] == "unavailable"
    assert row["filing_url"] == "https://www.sec.gov/Archives/edgar/data/320193/q.htm"
    buys = client.get(
        f"/api/fa/{acme}/insiders", params={"lookback": "2Y", "kind": "buy"}
    ).json()
    assert [r["code"]["value"] for r in buys["rows"]] == ["P"]
    assert buys["rows"][0]["price"]["status"] == "unavailable"


@needs_db
def test_insiders_empty_and_bad_lookback(client):
    empt = _id(client, "EMPT")
    body = client.get(f"/api/fa/{empt}/insiders").json()
    assert body["status"] == "unavailable"
    assert body["rows"] == []
    acme = _id(client, "ACME")
    assert (
        client.get(f"/api/fa/{acme}/insiders", params={"lookback": "soon"}).status_code
        == 422
    )


# ------------------------------------------------------------------ short
@needs_db
def test_short_interest_ok(client):
    acme = _id(client, "ACME")
    body = client.get(f"/api/fa/{acme}/short").json()
    assert body["status"] == "ok"
    assert body["short_interest"]["value"] == "15000000.0000"
    assert body["days_to_cover"]["value"] == "2.5000"
    assert body["pct_float"]["status"] == "unavailable"
    assert body["settlement_date"] == "2026-11-30"


@needs_db
def test_short_interest_finra_rows_unavailable_with_terms_reason(client):
    forn = _id(client, "FORN")
    body = client.get(f"/api/fa/{forn}/short").json()
    assert body["short_interest"]["status"] == "unavailable"
    assert "#86" in body["short_interest"]["reason"]
    assert body["days_to_cover"]["status"] == "unavailable"


@needs_db
def test_short_interest_empty(client):
    empt = _id(client, "EMPT")
    body = client.get(f"/api/fa/{empt}/short").json()
    assert body["status"] == "unavailable"
    assert body["settlement_date"] is None
    assert body["short_interest"]["status"] == "unavailable"


def test_fa_routes_have_no_write_method():
    # Read-only: POST to a read route is not a route at all.
    c = TestClient(create_app(session_factory=None), client=LAN)
    assert c.post("/api/fa/1/statements").status_code in (401, 405)


def test_openapi_lists_fa_routes():
    paths = set(create_app(session_factory=None).openapi()["paths"])
    for expected in [
        "/api/fa/{instrument_id}/statements",
        "/api/fa/{instrument_id}/restatements",
        "/api/fa/{instrument_id}/ratios",
        "/api/fa/{instrument_id}/ownership/summary",
        "/api/fa/{instrument_id}/holders",
        "/api/fa/{instrument_id}/insiders",
        "/api/fa/{instrument_id}/short",
    ]:
        assert expected in paths


def test_fixture_file_is_present():
    assert json.loads(FIXTURE.read_text())["cik"] == 320193


# ----------------------------------------------------------- restatements
REV_TAG = "us-gaap:Revenues"


def _restatement_items(body: dict) -> dict[str, dict]:
    return {i["tag"]: i for i in body["items"]}


@needs_db
def test_restatements_all_and_material_only(client):
    rstd = _id(client, "RSTD")
    body = client.get(f"/api/fa/{rstd}/restatements").json()
    assert body["status"] == "ok"
    assert body["total"] == 3 and body["material_count"] == 2
    items = _restatement_items(body)
    rev = items[REV_TAG]
    assert Decimal(rev["delta"]) == Decimal(200)
    assert Decimal(rev["pct_change"]) == Decimal(20)
    assert rev["material"] is True and rev["sign_flip"] is False
    assert rev["prior"]["accession"] == "0000555555-25-000001"
    assert rev["new"]["form"] == "10-K/A"
    assert rev["new"]["url"].startswith("https://")
    ni = items["us-gaap:NetIncomeLoss"]
    assert ni["sign_flip"] is True and ni["material"] is True
    assert items["us-gaap:Liabilities"]["material"] is False

    only = client.get(
        f"/api/fa/{rstd}/restatements", params={"material_only": "true"}
    ).json()
    assert {i["tag"] for i in only["items"]} == {REV_TAG, "us-gaap:NetIncomeLoss"}
    assert only["total"] == 3 and only["material_count"] == 2


@needs_db
def test_restatements_empty_and_unavailable(client):
    clen = client.get(f"/api/fa/{_id(client, 'CLEN')}/restatements").json()
    assert clen["status"] == "ok" and clen["items"] == [] and clen["total"] == 0
    empt = client.get(f"/api/fa/{_id(client, 'EMPT')}/restatements").json()
    assert empt["status"] == "unavailable" and empt["reason"]
    bare = client.get(f"/api/fa/{_id(client, 'BARE')}/restatements").json()
    assert bare["status"] == "unavailable"


@needs_db
def test_statement_cells_carry_restatement(client):
    rstd = _id(client, "RSTD")
    body = client.get(f"/api/fa/{rstd}/statements", params={"years": 5}).json()
    lines = {line["key"]: line for line in body["lines"]}
    cell = lines["revenue"]["cells"]["2024-12-31"]
    assert Decimal(cell["value"]) == Decimal(1200)
    r = cell["restatement"]
    assert Decimal(r["prior_value"]) == Decimal(1000)
    assert Decimal(r["new_value"]) == Decimal(1200)
    assert r["material"] is True and r["new"]["accession"] == cell["accession"]
    liab = lines["liabilities"]["cells"]["2024-12-31"]
    assert liab["restatement"]["material"] is False


@needs_db
def test_unrevised_cells_have_no_restatement(client):
    clen = _id(client, "CLEN")
    body = client.get(f"/api/fa/{clen}/statements").json()
    for line in body["lines"]:
        for cell in line["cells"].values():
            assert "restatement" not in cell


@needs_db
def test_val_audit_row_warn_pass_na(client, session_factory):
    from app.api.routers import val

    def row(symbol: str) -> dict:
        with session_factory() as s:
            return val._restatement_row(s, _id(client, symbol), "2026-12-06")

    warn = row("RSTD")
    assert warn["key"] == "xbrl_restatements" and warn["status"] == "WARN"
    assert warn["value"]["value"] == "2" and warn["reason"]
    assert row("CLEN")["status"] == "PASS"
    assert row("EMPT")["status"] == "N/A"
