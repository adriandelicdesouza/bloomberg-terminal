"""SEC EDGAR adapter (#83). Fixture responses only; no network in CI."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import sec
from platform_data.adapters.sec import (
    SecProvider,
    parse_companyfacts,
    validate_user_agent,
)
from platform_data.provider import ErrorKind, Provider, ProviderError
from platform_data.ratelimit import RateLimiter
from platform_data.result import Err, Ok, is_err, unwrap, unwrap_err

FIX = Path(__file__).parent / "fixtures" / "sec"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
UA = "Platform Research ops@platform-research.dev"  # test value, not a real contact


def _provider(status=200, body=b"", seen=None, ua=UA):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, content=body)

    return SecProvider(
        user_agent=ua,
        transport=httpx.MockTransport(handler),
        clock=lambda: NOW,
        limiter=RateLimiter(sec.RATE_LIMIT, sleep=lambda s: None),
    )


def test_provider_protocol_and_terms():
    p = _provider()
    assert isinstance(p, Provider)
    assert p.terms_checked == date(2026, 12, 6)
    assert sec.RATE_LIMIT.per_second == 5.0


@pytest.mark.parametrize(
    "ua",
    [
        None,
        "",
        "No Email Here",
        "Name test@example.com",
        "your name you@foo.test",
        "placeholder a@b.co",
    ],
)
def test_user_agent_is_required_and_validated(ua):
    with pytest.raises(ProviderError) as exc:
        validate_user_agent(ua)
    assert exc.value.kind is ErrorKind.TERMS
    if ua:
        assert ua not in str(exc.value)  # the value is never echoed


def test_no_request_without_user_agent():
    seen: list = []
    result = _provider(seen=seen, ua="").fetch({"op": "submissions", "cik": "320193"})
    assert isinstance(result, Err) and result.error.kind is ErrorKind.TERMS
    assert seen == []


def test_submissions_success_with_padded_cik_and_ua_header():
    seen: list[httpx.Request] = []
    result = _provider(
        body=(FIX / "submissions_aapl.json").read_bytes(), seen=seen
    ).fetch({"op": "submissions", "cik": "320193"})
    assert isinstance(result, Ok)
    assert str(seen[0].url) == "https://data.sec.gov/submissions/CIK0000320193.json"
    assert seen[0].headers["User-Agent"] == UA
    p = result.value
    assert p.meta["name"] == "Apple Inc." and p.meta["non_us_filer"] == "false"
    assert [o.series for o in p.values] == [
        "filing:10-K:0000320193-25-000079",
        "filing:10-Q:0000320193-25-000073",
    ]
    assert all(o.source == "sec_edgar" and o.retrieved_at == NOW for o in p.values)


def test_non_us_filer_flag():
    result = _provider(body=(FIX / "submissions_foreign.json").read_bytes()).fetch(
        {"op": "submissions", "cik": "1594805"}
    )
    assert isinstance(result, Ok)
    assert result.value.meta["non_us_filer"] == "true"
    assert all("non_us_filer" in o.flags for o in result.value.values)


def test_companyfacts_keep_tag_accession_and_decimal_values():
    result = _provider(body=(FIX / "companyfacts_aapl.json").read_bytes()).fetch(
        {"op": "companyfacts", "cik": "320193"}
    )
    assert isinstance(result, Ok)
    rev = [
        o for o in result.value.values if o.series.startswith("us-gaap:Revenues:USD")
    ]
    assert rev[0].series == "us-gaap:Revenues:USD:0000320193-25-000079"
    assert rev[0].value == Decimal("416161000000") and isinstance(rev[0].value, Decimal)
    assert rev[0].as_of == date(2025, 9, 27)
    _, facts = parse_companyfacts((FIX / "companyfacts_aapl.json").read_bytes())
    assert {f.taxonomy for f in facts} == {"us-gaap", "dei"}


def test_frames_url_and_rows():
    seen: list[httpx.Request] = []
    result = _provider(body=(FIX / "frames_ap.json").read_bytes(), seen=seen).fetch(
        {
            "op": "frames",
            "taxonomy": "us-gaap",
            "tag": "AccountsPayableCurrent",
            "unit": "USD",
            "period": "CY2019Q1I",
        }
    )
    assert isinstance(result, Ok)
    assert (
        seen[0].url.path
        == "/api/xbrl/frames/us-gaap/AccountsPayableCurrent/USD/CY2019Q1I.json"
    )
    assert len(result.value.values) == 2


@pytest.mark.parametrize(
    "status,kind",
    [
        (404, ErrorKind.NOT_FOUND),
        (429, ErrorKind.RATE_LIMITED),
        (503, ErrorKind.UNAVAILABLE),
        (403, ErrorKind.TERMS),
    ],
)
def test_http_errors(status, kind):
    result = _provider(status=status).fetch({"op": "companyfacts", "cik": "320193"})
    assert isinstance(result, Err) and result.error.kind is kind


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b'{"cik": 1}',
        # a string value where a number is required
        b'{"cik": 1, "facts": {"us-gaap": {"X": {"units": {"USD": [{"end": '
        b'"2025-01-01", "val": "12", "accn": "a", "filed": "2025-02-01"}]}}}}}',
    ],
)
def test_bad_data(body):
    result = _provider(body=body).fetch({"op": "companyfacts", "cik": "320193"})
    assert isinstance(result, Err) and result.error.kind is ErrorKind.BAD_DATA


@pytest.mark.parametrize(
    "request_",
    [
        {"op": "submissions", "cik": "AAPL"},
        {
            "op": "frames",
            "taxonomy": "us-gaap",
            "tag": "../x",
            "unit": "USD",
            "period": "CY2019",
        },
        {"op": "x"},
    ],
)
def test_bad_requests_send_nothing(request_):
    seen: list = []
    assert isinstance(_provider(seen=seen).fetch(request_), Err)
    assert seen == []


def test_domain_methods_return_err_provider_error():
    result = _provider(status=404).companyfacts("320193")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


@pytest.mark.live
def test_live_submissions():
    ua = sec.load_user_agent()
    if not ua:
        pytest.skip("SEC_USER_AGENT not set")
    assert SecProvider(user_agent=ua).submissions("320193")


DB_URL = os.environ.get("PF_TEST_DATABASE_URL")


@pytest.mark.skipif(not DB_URL, reason="set PF_TEST_DATABASE_URL (migrated to head)")
def test_store_filings_and_facts_idempotently():
    import psycopg
    from platform_data.adapters.sec import parse_submissions
    from platform_data.sec_store import store_companyfacts, store_submission

    conn = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    try:
        conn.execute("DELETE FROM source.reported_facts")
        conn.execute("DELETE FROM source.filings")
        sub = parse_submissions((FIX / "submissions_aapl.json").read_bytes())
        assert store_submission(conn, sub, NOW) == 2
        cik, facts = parse_companyfacts((FIX / "companyfacts_aapl.json").read_bytes())
        first = store_companyfacts(conn, cik, facts, NOW)
        again = store_companyfacts(conn, cik, facts, NOW)
        assert first == {
            "facts": 4,
            "inserted": 3,
            "filings": 1,
        }  # duplicate frame row skipped
        assert again["inserted"] == 0
        row = conn.execute(
            "SELECT f.accession, r.tag, r.value FROM source.reported_facts r "
            "JOIN source.filings f ON f.id = r.filing_id WHERE r.tag = 'Revenues'"
        ).fetchone()
        assert row == (
            "0000320193-25-000079",
            "Revenues",
            Decimal("416161000000.000000"),
        )
        assert conn.execute("SELECT count(*) FROM source.filings").fetchone()[0] == 2
    finally:
        conn.rollback()
        conn.close()


def test_business_address_parsed_in_full():
    from platform_data.adapters.sec import BusinessAddress, parse_submissions

    sub = parse_submissions((FIX / "submissions_business_address.json").read_bytes())
    assert sub.business_address == BusinessAddress(
        street1="1 INFINITE LOOP",
        street2="SUITE 400",
        city="CUPERTINO",
        state_or_country="CA",
        state_or_country_description="CALIFORNIA",
        zip_code="95014",
    )
    assert sub.country == "US"  # "CA" is California here, a US state code
    assert sub.non_us_filer is False


def test_business_address_partial_and_foreign_fixtures():
    from platform_data.adapters.sec import parse_submissions

    aapl = parse_submissions((FIX / "submissions_aapl.json").read_bytes())
    assert aapl.business_address is not None
    assert aapl.business_address.street1 == "ONE APPLE PARK WAY"
    assert aapl.business_address.city == "CUPERTINO"
    assert aapl.business_address.zip_code is None
    assert aapl.business_address.street2 is None

    foreign = parse_submissions((FIX / "submissions_foreign.json").read_bytes())
    assert foreign.business_address.state_or_country == "A6"
    assert foreign.business_address.street1 is None
    assert foreign.non_us_filer is True


def test_business_address_reaches_payload_meta():
    seen = []
    body = (FIX / "submissions_business_address.json").read_bytes()
    provider = _provider(body=body, seen=seen)
    result = provider.fetch({"op": "submissions", "cik": "1234567"})
    meta = unwrap(result).meta
    assert meta["hq_street1"] == "1 INFINITE LOOP"
    assert meta["hq_street2"] == "SUITE 400"
    assert meta["hq_city"] == "CUPERTINO"
    assert meta["hq_state_or_country"] == "CA"
    assert meta["hq_state_or_country_description"] == "CALIFORNIA"
    assert meta["hq_zip_code"] == "95014"


def test_missing_business_address_is_empty_meta():
    body = (
        b'{"cik": 1, "name": "X", "filings": {"recent": '
        b'{"accessionNumber": [], "form": [], "filingDate": []}}}'
    )
    result = _provider(body=body).fetch({"op": "submissions", "cik": "1"})
    meta = unwrap(result).meta
    assert meta["hq_street1"] == "" and meta["hq_zip_code"] == ""


def test_submissions_with_address_returns_filings_and_parsed_business_address():
    body = (FIX / "submissions_business_address.json").read_bytes()
    provider = _provider(body=body)
    observations, address = unwrap(provider.submissions_with_address("1234567"))
    assert len(observations) > 0
    assert address is not None
    assert address.street1 == "1 INFINITE LOOP"
    assert address.state_or_country == "CA"
    assert address.zip_code == "95014"


def test_submissions_with_address_without_business_block_is_none():
    body = (
        b'{"cik": 1, "name": "X", "filings": {"recent": '
        b'{"accessionNumber": [], "form": [], "filingDate": []}}}'
    )
    observations, address = unwrap(_provider(body=body).submissions_with_address("1"))
    assert observations == () and address is None
