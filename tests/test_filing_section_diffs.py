"""Filing section store, worker wiring and API routes (#748 Phase 2).

No live network: the SEC source is a fake. DB tests need a disposable Postgres 17
database in PF_TEST_DATABASE_URL.
"""

from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from platform_data.provider import ErrorKind, ProviderError
from platform_data.result import Err, Ok

from app.api.main import create_app

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[1]
LAN = ("192.168.2.40", 50000)
NOW = dt.datetime(2026, 12, 29, 12, 0, tzinfo=dt.UTC)
CIK = "0000555555"
UA = "bbt-route-tests contact@mailbox.net"

pytestmark = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)

ACC1, ACC2, ACC3 = (f"0000555555-2{n}-000001" for n in (4, 5, 6))
TOC = "<p>Item 1A. Risk Factors</p><p>Item 1B. Unresolved</p><p>Item 7. MD&amp;A</p>"


def tenk(risks: list[str], mdna: list[str]) -> bytes:
    def ps(items: list[str]) -> str:
        return "".join(f"<p>{p}</p>" for p in items)

    return (
        f"<html><body>{TOC}<div>Item 1A. Risk Factors</div>{ps(risks)}"
        f"<div>Item 1B. Unresolved</div><div>Item 7. MD&amp;A</div>{ps(mdna)}"
        "<div>Item 8. Statements</div></body></html>"
    ).encode()


DOCS = {
    ACC1: tenk(["Risk A.", "Risk B."], ["Sales up."]),
    ACC2: tenk(["Risk A.", "Risk B2.", "Risk C."], ["Sales up."]),
}


@dataclass(frozen=True)
class _Row:
    accession: str
    primary_document: str | None


@dataclass(frozen=True)
class _Sub:
    filings: tuple[_Row, ...]


@dataclass(frozen=True)
class _Doc:
    content: bytes
    sha256: str
    raw_ref: str | None


class FakeSource:
    def __init__(self, docs=None, primary="a.htm", fail=()):
        self.docs = DOCS if docs is None else docs
        self.primary = primary
        self.fail = set(fail)
        self.fetched: list[str] = []

    def submissions_detail(self, cik):
        return Ok(_Sub(tuple(_Row(a, self.primary) for a in self.docs)))

    def fetch_filing_document(self, cik, accession, primary_document):
        import hashlib

        self.fetched.append(accession)
        if accession in self.fail:
            raise ProviderError("sec_edgar", ErrorKind.UNAVAILABLE, "down")
        body = self.docs[accession]
        return _Doc(body, hashlib.sha256(body).hexdigest(), f"sec_edgar/x/{accession}")


@pytest.fixture(scope="module")
def engine():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    eng = create_engine(DB_URL)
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
    os.environ["DATABASE_URL"] = DB_URL
    command.upgrade(Config(str(ROOT / "app" / "migrations" / "alembic.ini")), "head")
    yield eng
    eng.dispose()


@pytest.fixture
def seeded(engine, monkeypatch):
    """One instrument with CIK and three filings (two 10-K, one 8-K); clean tables."""
    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker

    from app.api.db.models_ref import Currency, Instrument, InstrumentIdentifier
    from app.api.db.models_source import Filing

    monkeypatch.setenv("SEC_USER_AGENT", UA)
    monkeypatch.setenv("TERMINAL_API_TOKEN", "test-token-0123456789")
    from app.worker import ondemand

    monkeypatch.setattr(ondemand, "ensure", lambda s, i: ondemand.Loaded(s, True))
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as s:
        s.execute(text("DELETE FROM source.filing_section_diffs"))
        s.execute(text("DELETE FROM source.filing_sections"))
        s.execute(text("DELETE FROM source.filings"))
        s.execute(text("DELETE FROM ref.instrument_identifiers"))
        s.execute(text("DELETE FROM ref.instruments"))
        s.merge(Currency(code="USD", name="US Dollar", minor_units=2, source="t"))
        s.flush()
        inst = Instrument(
            kind="equity",
            display_symbol="DIFF",
            name="Diff Co",
            native_currency="USD",
            is_active=True,
            source="t",
            retrieved_at=NOW,
        )
        s.add(inst)
        s.flush()
        s.add(
            InstrumentIdentifier(
                instrument_id=inst.id,
                scheme="cik",
                value=CIK,
                valid_from=dt.date(2020, 1, 1),
                source="t",
                retrieved_at=NOW,
            )
        )
        for acc, form, filed in (
            (ACC1, "10-K", dt.date(2024, 2, 1)),
            (ACC2, "10-K", dt.date(2025, 2, 1)),
            (ACC3, "8-K", dt.date(2026, 1, 5)),
        ):
            s.add(
                Filing(
                    cik=CIK,
                    accession=acc,
                    form=form,
                    filed_date=filed,
                    url=f"https://www.sec.gov/Archives/edgar/data/555555/{acc}/",
                    instrument_id=inst.id,
                    source="sec",
                    retrieved_at=NOW,
                )
            )
        s.commit()
        iid = inst.id
    yield factory, iid


def _conn():
    import psycopg

    return psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))


def _ingest(source, new):
    from app.worker import filings

    with _conn() as conn:
        out = filings.ingest_sections(conn, source, 1, CIK, new, NOW)
        conn.commit()
    return out


def _scalar(sql, *args):
    with _conn() as conn:
        return conn.execute(sql, args).fetchone()[0]


def test_worker_stores_primary_document_sections_and_diff(seeded):
    source = FakeSource()
    counts, flags = _ingest(source, [ACC1, ACC2, ACC3])
    assert flags == []
    assert counts == {"sections_stored": 4, "diffs_stored": 2}
    assert source.fetched == [ACC1, ACC2]  # the 8-K is never downloaded
    assert (
        _scalar("SELECT primary_document FROM source.filings WHERE accession=%s", ACC2)
        == "a.htm"
    )
    row = _scalar(
        "SELECT added_count || '/' || removed_count || '/' || unchanged_count "
        "FROM source.filing_section_diffs d JOIN source.filings f ON f.id=d.filing_id "
        "WHERE f.accession=%s AND d.section='risk_factors'",
        ACC2,
    )
    assert row == "2/1/1"


def test_worker_is_idempotent(seeded):
    _ingest(FakeSource(), [ACC1, ACC2])
    counts, _ = _ingest(FakeSource(), [ACC1, ACC2])
    assert counts == {"sections_stored": 0, "diffs_stored": 0}
    assert _scalar("SELECT count(*) FROM source.filing_sections") == 4
    assert _scalar("SELECT count(*) FROM source.filing_section_diffs") == 2


def test_worker_degrades_without_primary_document(seeded):
    source = FakeSource(primary=None)
    counts, flags = _ingest(source, [ACC1, ACC2])
    assert counts == {"sections_stored": 0, "diffs_stored": 0}
    assert flags == [] and source.fetched == []


def test_worker_flags_failed_download_and_keeps_the_rest(seeded):
    source = FakeSource(fail={ACC1})
    counts, flags = _ingest(source, [ACC1, ACC2])
    assert [f[1] for f in flags] == ["sections_failed"]
    assert counts == {"sections_stored": 2, "diffs_stored": 0}  # no prior to diff


def test_worker_skips_sources_without_the_capability(seeded):
    class Old:
        pass

    assert _ingest(Old(), [ACC1]) == (
        {"sections_stored": 0, "diffs_stored": 0},
        [],
    )


def test_worker_flags_submissions_failure(seeded):
    class Down(FakeSource):
        def submissions_detail(self, cik):
            return Err(ProviderError("sec_edgar", ErrorKind.UNAVAILABLE, "down"))

    _, flags = _ingest(Down(), [ACC1])
    assert [f[1] for f in flags] == ["sections_failed"]


@pytest.fixture
def client(seeded):
    factory, _ = seeded
    return TestClient(create_app(session_factory=factory), client=LAN)


def test_routes_list_and_detail(seeded, client):
    _, iid = seeded
    _ingest(FakeSource(), [ACC1, ACC2])
    lst = client.get(f"/api/fa/{iid}/filing-diffs").json()
    assert lst["status"] == "ok"
    assert {r["section"] for r in lst["rows"]} == {"risk_factors", "mdna"}
    risk = next(r for r in lst["rows"] if r["section"] == "risk_factors")
    assert (risk["accession"], risk["prior_accession"]) == (ACC2, ACC1)
    assert (risk["added_count"], risk["removed_count"]) == (2, 1)
    assert "added" not in risk

    only = client.get(f"/api/fa/{iid}/filing-diffs", params={"section": "mdna"}).json()
    assert [r["section"] for r in only["rows"]] == ["mdna"]

    det = client.get(f"/api/fa/{iid}/filings/{ACC2}/diff").json()
    body = next(s for s in det["sections"] if s["section"] == "risk_factors")
    assert body["added"] == ["Risk B2.", "Risk C."] and body["removed"] == ["Risk B."]
    assert body["hunks"][0]["op"] == "replace"


def test_filings_list_carries_diff_summary_only_where_it_exists(seeded, client):
    _, iid = seeded
    _ingest(FakeSource(), [ACC1, ACC2])
    rows = client.get(f"/api/fa/{iid}/filings").json()["rows"]
    by_acc = {r["accession"]["value"]: r for r in rows}
    assert by_acc[ACC2]["diff_summary"]["risk_factors"]["added_count"] == 2
    assert "diff_summary" not in by_acc[ACC1]
    assert "diff_summary" not in by_acc[ACC3]


def test_routes_report_unavailable_when_nothing_stored(seeded, client):
    _, iid = seeded
    assert client.get(f"/api/fa/{iid}/filing-diffs").json()["status"] == "unavailable"
    res = client.get(f"/api/fa/{iid}/filings/{ACC2}/diff").json()
    assert res["status"] == "unavailable" and res["sections"] == []
    assert client.get("/api/fa/999999/filing-diffs").status_code == 404
    bad = client.get(f"/api/fa/{iid}/filing-diffs", params={"section": "x"})
    assert bad.status_code == 422


def test_routes_are_read_only(client):
    assert client.post("/api/fa/1/filing-diffs").status_code in (401, 405)
