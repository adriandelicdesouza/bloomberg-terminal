"""SEC Form 4 insider transactions (#85). Fixture responses only."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import sec
from platform_data.adapters.sec import SecProvider
from platform_data.adapters.sec_form4 import Form4Source, parse_form4, raw_document
from platform_data.provider import ErrorKind, ProviderError
from platform_data.ratelimit import RateLimiter
from platform_data.result import unwrap

FIX = Path(__file__).parent / "fixtures" / "sec"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
UA = "Platform Research ops@platform-research.dev"
ACC = "0001234567-25-000001"


def _sec(routes: dict[str, tuple[int, bytes]], seen: list | None = None) -> SecProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        status, body = routes.get(str(request.url), (404, b""))
        return httpx.Response(status, content=body)

    return SecProvider(
        user_agent=UA,
        transport=httpx.MockTransport(handler),
        clock=lambda: NOW,
        limiter=RateLimiter(sec.RATE_LIMIT, sleep=lambda s: None),
    )


SUB_URL = "https://data.sec.gov/submissions/CIK0000320193.json"
DOC_URL = (
    "https://www.sec.gov/Archives/edgar/data/320193/000123456725000001/wk-form4_1.xml"
)


def test_parse_form4_non_derivative_rows():
    rows, skipped = parse_form4((FIX / "form4_sample.xml").read_bytes(), ACC)
    assert skipped == 1
    assert [(r.line, r.code, r.shares, r.price) for r in rows] == [
        (1, "S", Decimal("1000"), Decimal("270.15")),
        (2, "G", Decimal("200"), None),
    ]
    assert rows[0].issuer_cik == "0000320193" and rows[0].filer_cik == "0001234567"
    assert rows[0].owned_after == Decimal("50000") and rows[0].tx_date == date(
        2025, 11, 3
    )


def test_raw_document_strips_xsl_prefix():
    assert raw_document("xslF345X05/wk-form4_1.xml") == "wk-form4_1.xml"
    assert raw_document("form4.xml") == "form4.xml"


def test_source_reads_only_form4_filings_and_flags_missing_price():
    seen: list[str] = []
    src = Form4Source(
        _sec(
            {
                SUB_URL: (200, (FIX / "submissions_aapl_form4.json").read_bytes()),
                DOC_URL: (200, (FIX / "form4_sample.xml").read_bytes()),
            },
            seen,
        )
    )
    obs = unwrap(src.insider_tx("320193"))
    assert seen == [SUB_URL, DOC_URL]  # 10-K and 10-Q documents are not fetched
    assert [o.series for o in obs] == [
        f"form4:0000320193:{ACC}:1:S",
        f"form4:0000320193:{ACC}:2:G",
    ]
    assert obs[0].value == Decimal("1000") and obs[0].source == "sec_edgar"
    assert obs[0].retrieved_at is not None and obs[0].retrieved_at.tzinfo is not None
    assert "missing" in obs[1].flags and not obs[0].flags


@pytest.mark.parametrize(
    "status,body,kind",
    [
        (404, b"", ErrorKind.NOT_FOUND),
        (429, b"", ErrorKind.RATE_LIMITED),
        (200, b"<html>no</html>", ErrorKind.BAD_DATA),
        (200, b"<ownershipDocument><issuer/></ownershipDocument>", ErrorKind.BAD_DATA),
    ],
)
def test_document_errors(status, body, kind):
    src = Form4Source(
        _sec(
            {
                SUB_URL: (200, (FIX / "submissions_aapl_form4.json").read_bytes()),
                DOC_URL: (status, body),
            }
        )
    )
    with pytest.raises(ProviderError) as exc:
        src.rows("320193")
    assert exc.value.kind is kind


def test_bad_cik():
    with pytest.raises(ProviderError):
        Form4Source(_sec({})).rows("AAPL")


@pytest.mark.live
def test_live_form4():
    ua = sec.load_user_agent()
    if not ua:
        pytest.skip("SEC_USER_AGENT not set")
    assert (
        Form4Source(SecProvider(user_agent=ua), max_filings=2).rows("320193")
        is not None
    )


DB_URL = os.environ.get("PF_TEST_DATABASE_URL")


@pytest.mark.skipif(not DB_URL, reason="set PF_TEST_DATABASE_URL (migrated to head)")
def test_store_insider_tx_idempotently():
    import psycopg
    from platform_data.sec_store import store_insider_tx

    rows, _ = parse_form4((FIX / "form4_sample.xml").read_bytes(), ACC)
    conn = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    try:
        conn.execute("DELETE FROM fin.insider_tx")
        assert store_insider_tx(conn, rows, NOW) == 2
        assert store_insider_tx(conn, rows, NOW) == 0
        price = conn.execute(
            "SELECT price FROM fin.insider_tx WHERE code = 'G'"
        ).fetchone()[0]
        assert price is None
    finally:
        conn.rollback()
        conn.close()
