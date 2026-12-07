"""Atlanta Fed MPT adapter tests (issue #89). Recorded responses only, no network.

The live test is skipped unless ``PLATFORM_LIVE_TESTS=1`` is set, so CI never
hits the source.
"""

from __future__ import annotations

import io
import os
import re
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import atl_mpt
from platform_data.adapters.atl_mpt import AtlMptProvider, parse_workbook
from platform_data.provider import ErrorKind, Provider
from platform_data.result import Err, Ok, unwrap_err

FIXTURES = Path(__file__).parent / "fixtures" / "atl_mpt"
WORKBOOK = (FIXTURES / "mpt_histdata_trimmed.xlsx").read_bytes()
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
WINDOW = date(2026, 12, 16)  # reference_start present in the recorded workbook


def _provider(handler: object) -> AtlMptProvider:
    return AtlMptProvider(
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
        clock=lambda: NOW,
    )


def _serve(status: int = 200, content: bytes = WORKBOOK):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["User-Agent"].startswith("platform-data/")
        return httpx.Response(status, content=content)

    return handler


def _rewrite_first_value(replacement: bytes) -> bytes:
    """Recorded workbook with cell E2 rewritten by ``replacement`` (regex template)."""
    src = zipfile.ZipFile(io.BytesIO(WORKBOOK))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/worksheets/sheet3.xml":
                data, count = re.subn(_FIRST_VALUE_CELL, replacement, data, count=1)
                assert count == 1, "fixture value cell not found"
            out.writestr(name, data)
    return buf.getvalue()


def test_provider_protocol_and_metadata() -> None:
    provider = _provider(_serve())
    assert isinstance(provider, Provider)
    assert provider.id == "atl_mpt"
    assert provider.terms_checked == date(2026, 12, 6)
    assert provider.rate_limit.per_second == 0.5
    assert atl_mpt.TERMS_CHECKED == date(2026, 12, 6)
    assert all(u.startswith("https://www.atlantafed.org/") for u in atl_mpt.TERMS_URLS)
    provider.close()


def test_success_latest_returns_only_latest_observation_date() -> None:
    result = _provider(_serve()).fetch({})
    assert isinstance(result, Ok)
    payload = result.value
    assert len(payload.values) == 40
    assert {o.as_of for o in payload.values} == {date(2026, 12, 3)}
    assert payload.raw_ref is None
    assert payload.meta["reference_start"] == "latest"
    for obs in payload.values:
        assert obs.source == "atl_mpt"
        assert obs.retrieved_at == NOW
        assert obs.vintage is None
        assert obs.value is None or isinstance(obs.value, Decimal)


def test_success_for_one_reference_window_with_exact_values() -> None:
    result = _provider(_serve()).fetch({"reference_start": WINDOW.isoformat()})
    assert isinstance(result, Ok)
    by_series = {o.series: o for o in result.value.values}
    mean = by_series["MPT|2026-12-16|375bps - 400bps|Rate: mean"]
    assert mean.value == Decimal("429.98")
    assert mean.as_of == date(2026, 12, 3)
    cut = by_series["MPT|2026-12-16|375bps - 400bps|Prob: cut"]
    assert cut.value == Decimal("0.30")
    assert all(o.flags == frozenset() for o in result.value.values)


def test_not_found_for_unknown_reference_window() -> None:
    result = _provider(_serve()).fetch({"reference_start": "2099-01-01"})
    error = unwrap_err(result)
    assert error.kind is ErrorKind.NOT_FOUND
    assert not error.retryable


def test_http_404_is_not_found() -> None:
    error = unwrap_err(_provider(_serve(404, b"gone")).fetch({}))
    assert error.kind is ErrorKind.NOT_FOUND


def test_rate_limited_is_retryable() -> None:
    error = unwrap_err(_provider(_serve(429, b"slow down")).fetch({}))
    assert error.kind is ErrorKind.RATE_LIMITED
    assert error.retryable


def test_server_error_is_unavailable_and_retryable() -> None:
    error = unwrap_err(_provider(_serve(503, b"busy")).fetch({}))
    assert error.kind is ErrorKind.UNAVAILABLE
    assert error.retryable


def test_forbidden_is_terms() -> None:
    error = unwrap_err(_provider(_serve(403, b"no")).fetch({}))
    assert error.kind is ErrorKind.TERMS
    assert not error.retryable


def test_network_error_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    error = unwrap_err(_provider(handler).fetch({}))
    assert error.kind is ErrorKind.UNAVAILABLE


def test_html_error_page_is_bad_data() -> None:
    html = (FIXTURES / "error_page.html").read_bytes()
    error = unwrap_err(_provider(_serve(200, html)).fetch({}))
    assert error.kind is ErrorKind.BAD_DATA
    assert not error.retryable


def test_bad_reference_start_is_bad_data() -> None:
    error = unwrap_err(_provider(_serve()).fetch({"reference_start": "not-a-date"}))
    assert error.kind is ErrorKind.BAD_DATA


# First value cell of the first data row (column E, stored as a shared string).
_FIRST_VALUE_CELL = (
    # E1 is the header, so skip it: E followed by 2-9, or by 1 and more digits.
    rb'(<(?:\w+:)?c r="E(?:[2-9]\d*|1\d+)")'
    rb' t="s"><(?:\w+:)?v>\d+</(?:\w+:)?v></(?:\w+:)?c>'
)


def test_non_numeric_value_is_bad_data_not_a_fake_value() -> None:
    # Rewrite the first value cell with text. The whole payload must fail.
    bad = _rewrite_first_value(rb'\1 t="str"><ns0:v>abc</ns0:v></ns0:c>')
    result = parse_workbook(bad, retrieved_at=NOW, reference_start=WINDOW)
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_blank_value_is_none_with_missing_flag() -> None:
    blank = _rewrite_first_value(rb"\1 />")
    result = parse_workbook(blank, retrieved_at=NOW, reference_start=WINDOW)
    assert isinstance(result, Ok)
    flagged = [o for o in result.value.values if o.value is None]
    assert len(flagged) == 1
    assert flagged[0].flags == frozenset({"missing"})


def test_workbook_without_data_sheet_is_bad_data() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        out.writestr("xl/workbook.xml", "<workbook/>")
        out.writestr("xl/_rels/workbook.xml.rels", "<Relationships/>")
    result = parse_workbook(buf.getvalue(), retrieved_at=NOW)
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live test: set PLATFORM_LIVE_TESTS=1 to run against atlantafed.org",
)
@pytest.mark.live
def test_live_workbook_parses() -> None:
    provider = AtlMptProvider()
    result = provider.fetch({})
    provider.close()
    assert isinstance(result, Ok), result
    assert result.value.values
