"""SEC 13F data set adapter (#84). Fixture ZIP only; no network in CI."""

from __future__ import annotations

import io
import os
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import sec
from platform_data.adapters.sec import SecProvider, load_user_agent
from platform_data.adapters.sec_13f import Form13FSource
from platform_data.provider import ErrorKind
from platform_data.ratelimit import RateLimiter
from platform_data.result import is_err, is_ok, unwrap, unwrap_err

FIX = Path(__file__).parent / "fixtures" / "sec_13f" / "form13f_sample.zip"
NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
UA = "Platform Research ops@platform-research.dev"  # test value, not a real contact
URL = "https://www.sec.gov/files/structureddata/data/form-13f-data-sets/sample_form13f.zip"
MSFT = "594918104"
CUSIPS = {"MSFT": MSFT, "AAPL": "037833100"}


def _limiter() -> RateLimiter:
    return RateLimiter(sec.RATE_LIMIT, sleep=lambda s: None)


def _provider(body: bytes = b"", status: int = 200, seen=None, ua=UA) -> SecProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, content=body)

    return SecProvider(
        user_agent=ua,
        transport=httpx.MockTransport(handler),
        clock=lambda: NOW,
        limiter=_limiter(),
    )


def _source(provider: SecProvider, **kw) -> Form13FSource:
    return Form13FSource(provider, dataset_url=URL, instrument_cusips=CUSIPS, **kw)


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buf.getvalue()


SAMPLE = FIX.read_bytes()
SUB_HEADER = "ACCESSION_NUMBER\tFILING_DATE\tSUBMISSIONTYPE\tCIK\tPERIODOFREPORT\n"


def test_success_returns_typed_holdings_with_provenance():
    result = _source(_provider(SAMPLE)).holdings_13f("MSFT")
    rows = sorted(unwrap(result), key=lambda r: r.filer_cik)
    assert [r.filer_cik for r in rows] == ["0000111111", "0000222222"]
    first, second = rows
    assert first.filer_name == "ALPHA CAPITAL LLC"
    assert first.period == date(2025, 12, 31)
    assert first.filed == date(2026, 2, 3)
    assert first.value == Decimal("1500000")
    assert first.shares == Decimal("5000")
    assert first.shares_type == "SH"
    assert first.cusip == MSFT and first.instrument == "MSFT"
    assert first.retrieved_at == NOW
    assert first.source_url == URL
    assert "value_from_thousands" not in first.flags  # filed 2026: whole dollars
    # Amendment kept and flagged; CUSIP with trailing space matched; put kept.
    assert second.form_type == "13F-HR/A"
    assert {"amendment", "no_coverpage", "put_call"} <= second.flags
    assert second.put_call == "Put"
    assert second.filer_name is None


def test_only_matching_cusip_rows_are_kept():
    rows = unwrap(_source(_provider(SAMPLE)).holdings_13f("AAPL"))
    assert {r.filer_cik for r in rows} == {"0000111111", "0000333333"}
    assert all(r.cusip == "037833100" for r in rows)


def test_zip_downloaded_once_when_cached(tmp_path):
    seen: list[httpx.Request] = []
    source = _source(_provider(SAMPLE, seen=seen), cache_dir=tmp_path)
    unwrap(source.holdings_13f("MSFT"))
    unwrap(source.holdings_13f("AAPL"))
    assert len(seen) == 1
    assert (tmp_path / "sample_form13f.zip").exists()
    assert not (tmp_path / "sample_form13f.zip.part").exists()


def test_no_match_is_empty_not_error():
    source = Form13FSource(
        _provider(SAMPLE),
        dataset_url=URL,
        instrument_cusips={"NONE": "000000000"},
    )
    assert unwrap(source.holdings_13f("NONE")) == []


def test_unmapped_instrument_is_not_found():
    result = _source(_provider(SAMPLE)).holdings_13f("ZZZZ")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


def test_malformed_cusip_is_bad_data():
    source = Form13FSource(
        _provider(SAMPLE), dataset_url=URL, instrument_cusips={"X": "bad cusip"}
    )
    assert unwrap_err(source.holdings_13f("X")).kind is ErrorKind.BAD_DATA


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (404, ErrorKind.NOT_FOUND),
        (429, ErrorKind.RATE_LIMITED),
        (503, ErrorKind.UNAVAILABLE),
        (403, ErrorKind.TERMS),
    ],
)
def test_http_failures_map_to_kinds(status, kind):
    result = _source(_provider(b"", status=status)).holdings_13f("MSFT")
    assert unwrap_err(result).kind is kind


def test_missing_user_agent_is_terms_and_sends_nothing():
    seen: list[httpx.Request] = []
    result = _source(_provider(SAMPLE, seen=seen, ua="")).holdings_13f("MSFT")
    assert unwrap_err(result).kind is ErrorKind.TERMS
    assert seen == []


def test_not_a_zip_is_bad_data():
    result = _source(_provider(b"<html>not a zip</html>")).holdings_13f("MSFT")
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_missing_column_is_bad_data():
    body = _zip(
        {
            "SUBMISSION.tsv": SUB_HEADER,
            "COVERPAGE.tsv": "ACCESSION_NUMBER\tFILINGMANAGER_NAME\n",
            "INFOTABLE.tsv": "ACCESSION_NUMBER\tCUSIP\tSSHPRNAMT\n"
            "0000111111-26-000001\t594918104\t5000\n",
        }
    )
    result = _source(_provider(body)).holdings_13f("MSFT")
    error = unwrap_err(result)
    assert error.kind is ErrorKind.BAD_DATA
    assert "VALUE" in error.message


def test_non_numeric_value_is_bad_data():
    body = _zip(
        {
            "SUBMISSION.tsv": SUB_HEADER
            + "0000111111-26-000001\t03-FEB-2026\t13F-HR\t111111\t31-DEC-2025\n",
            "COVERPAGE.tsv": "ACCESSION_NUMBER\tFILINGMANAGER_NAME\n",
            "INFOTABLE.tsv": (
                "ACCESSION_NUMBER\tCUSIP\tVALUE\tSSHPRNAMT\tSSHPRNAMTTYPE\tPUTCALL\t"
                "NAMEOFISSUER\n0000111111-26-000001\t594918104\tlots\t5\tSH\t\tX\n"
            ),
        }
    )
    result = _source(_provider(body)).holdings_13f("MSFT")
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_pre_2023_values_are_converted_from_thousands():
    """Pre-2023-01-03 filings report VALUE in thousands; the adapter returns dollars."""
    rows = []
    for acc, filed in (
        ("0000111111-22-000001", "30-DEC-2022"),
        ("0000111111-23-000001", "03-JAN-2023"),
    ):
        rows.append((acc, filed))
    body = _zip(
        {
            "SUBMISSION.tsv": SUB_HEADER
            + "".join(f"{a}\t{f}\t13F-HR\t111111\t30-SEP-2022\n" for a, f in rows),
            "COVERPAGE.tsv": "ACCESSION_NUMBER\tFILINGMANAGER_NAME\n",
            "INFOTABLE.tsv": (
                "ACCESSION_NUMBER\tCUSIP\tVALUE\tSSHPRNAMT\tSSHPRNAMTTYPE\tPUTCALL\t"
                "NAMEOFISSUER\n"
                + "".join(f"{a}\t594918104\t1500\t5\tSH\t\tX\n" for a, _ in rows)
            ),
        }
    )
    got = {
        r.accession: r for r in unwrap(_source(_provider(body)).holdings_13f("MSFT"))
    }
    old, new = got["0000111111-22-000001"], got["0000111111-23-000001"]
    assert old.value == Decimal("1500000") and "value_from_thousands" in old.flags
    assert new.value == Decimal("1500") and "value_from_thousands" not in new.flags


@pytest.mark.live
def test_live_dataset_download_and_scan(tmp_path):
    """Hits sec.gov. Set SEC_13F_DATASET_URL to the exact data set ZIP to check."""
    url = os.environ["SEC_13F_DATASET_URL"]
    provider = SecProvider(user_agent=load_user_agent(), limiter=_limiter())
    source = Form13FSource(
        provider, dataset_url=url, instrument_cusips=CUSIPS, cache_dir=tmp_path
    )
    assert is_ok(source.holdings_13f("MSFT"))
