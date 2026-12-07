"""World Bank adapter tests (issue #81). Mocked HTTP only; no network in CI."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import intl
from platform_data.adapters.intl import WorldBankProvider
from platform_data.archive import RawArchive
from platform_data.provider import ErrorKind, Provider
from platform_data.result import is_err, unwrap, unwrap_err

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
SERIES = "CAN.NY.GDP.MKTP.CD"
START = date(2021, 1, 1)
END = date(2023, 12, 31)


def _rows(values: dict[str, str | None]) -> list[dict]:
    return [
        {
            "indicator": {"id": "NY.GDP.MKTP.CD", "value": "GDP (current US$)"},
            "country": {"id": "CA", "value": "Canada"},
            "countryiso3code": "CAN",
            "date": year,
            "value": value,
            "unit": "",
            "obs_status": "",
            "decimal": 0,
        }
        for year, value in values.items()
    ]


def _raw(text: str) -> bytes:
    return text.encode()


def _provider(
    handler: Callable[[httpx.Request], httpx.Response],
    sleeps: list[float] | None = None,
    archive: RawArchive | None = None,
) -> WorldBankProvider:
    return WorldBankProvider(
        transport=httpx.MockTransport(handler),
        archive=archive,
        clock=lambda: NOW,
        sleep=(sleeps if sleeps is not None else []).append,
    )


def _always(
    status: int, body: bytes = b""
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body)

    return handler


def _counting(body: bytes, status: int = 200) -> tuple[list[httpx.Request], Callable]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, content=body)

    return seen, handler


def test_provider_protocol_and_terms_metadata() -> None:
    provider = _provider(_always(200))
    assert isinstance(provider, Provider)
    assert provider.id == "world_bank"
    assert provider.terms_checked == date(2026, 12, 7) == intl.TERMS_CHECKED
    assert all(url.startswith("https://") for url in intl.TERMS_URLS)


def test_success_parses_exact_decimals_with_provenance(tmp_path: Path) -> None:
    # Raw text keeps the decimal form exact (the adapter parses floats as strings).
    body = _raw(
        '[{"page": 1, "pages": 1, "per_page": 1000, "total": 3}, ['
        '{"date": "2023", "value": 2139.8012345678, "countryiso3code": "CAN"},'
        '{"date": "2022", "value": 2117.8, "countryiso3code": "CAN"},'
        '{"date": "2021", "value": null, "countryiso3code": "CAN"}]]'
    )
    seen, handler = _counting(body)
    archive = RawArchive(tmp_path)
    values = unwrap(
        _provider(handler, archive=archive).observations(SERIES, START, END)
    )
    assert [v.as_of for v in values] == [
        date(2021, 1, 1),
        date(2022, 1, 1),
        date(2023, 1, 1),
    ]
    by_year = {v.as_of.year: v for v in values}
    assert by_year[2023].value == Decimal("2139.8012345678")
    assert by_year[2023].source == "world_bank"
    assert by_year[2023].series == "CAN.NY.GDP.MKTP.CD"
    assert by_year[2023].retrieved_at == NOW
    assert by_year[2021].value is None and "no_value" in by_year[2021].flags
    params = seen[0].url.params
    assert params["date"] == "2021:2023"
    assert params["format"] == "json"
    assert seen[0].url.path == "/v2/country/CAN/indicator/NY.GDP.MKTP.CD"
    raw = unwrap(
        _provider(handler, archive=archive).fetch(
            {
                "op": "observations",
                "series": SERIES,
                "start": "2021-01-01",
                "end": "2023-12-31",
            }
        )
    )
    assert raw.raw_ref is not None


def test_pages_are_followed_until_pages_exhausted() -> None:
    page1 = _raw(
        '[{"page": 1, "pages": 2, "per_page": 1000, "total": 2},'
        '[{"date": "2023", "value": 1.5, "countryiso3code": "CAN"}]]'
    )
    page2 = _raw(
        '[{"page": 2, "pages": 2, "per_page": 1000, "total": 2},'
        '[{"date": "2022", "value": 1.25, "countryiso3code": "CAN"}]]'
    )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, content=page1 if request.url.params["page"] == "1" else page2
        )

    values = unwrap(_provider(handler).observations(SERIES, START, END))
    assert len(seen) == 2
    assert [v.as_of.year for v in values] == [2022, 2023]


def test_not_found_for_invalid_indicator_message() -> None:
    body = _raw(
        '[{"message": [{"id": "120", "key": "Invalid value", '
        '"value": "The provided parameter value is not valid."}]}]'
    )
    error = unwrap_err(
        _provider(_always(200, body)).observations("CAN.NOT.REAL", START, END)
    )
    assert error.kind is ErrorKind.NOT_FOUND


def test_not_found_when_rows_are_null() -> None:
    body = _raw('[{"page": 1, "pages": 1, "total": 0}, null]')
    error = unwrap_err(_provider(_always(200, body)).observations(SERIES, START, END))
    assert error.kind is ErrorKind.NOT_FOUND


def test_not_found_for_malformed_series_id_without_http() -> None:
    seen, handler = _counting(b"[]")
    error = unwrap_err(_provider(handler).observations("canada", START, END))
    assert error.kind is ErrorKind.NOT_FOUND
    assert seen == []


def test_rate_limited_http_429_retries_then_returns_rate_limited() -> None:
    seen, handler = _counting(b"", status=429)
    sleeps: list[float] = []
    error = unwrap_err(
        _provider(handler, sleeps=sleeps).observations(SERIES, START, END)
    )
    assert error.kind is ErrorKind.RATE_LIMITED
    assert len(seen) == 3


def test_bad_data_not_a_meta_data_array_is_not_retried() -> None:
    seen, handler = _counting(b'{"error": "unexpected"}')
    error = unwrap_err(_provider(handler).observations(SERIES, START, END))
    assert error.kind is ErrorKind.BAD_DATA
    assert len(seen) == 1


def test_bad_data_non_numeric_value() -> None:
    body = _raw('[{"page": 1, "pages": 1}, [{"date": "2023", "value": "n/a"}]]')
    error = unwrap_err(_provider(_always(200, body)).observations(SERIES, START, END))
    assert error.kind is ErrorKind.BAD_DATA


def test_bad_data_non_annual_date() -> None:
    body = _raw('[{"page": 1, "pages": 1}, [{"date": "2023Q1", "value": 1}]]')
    error = unwrap_err(_provider(_always(200, body)).observations(SERIES, START, END))
    assert error.kind is ErrorKind.BAD_DATA


def test_bad_data_year_outside_requested_range() -> None:
    body = _raw('[{"page": 1, "pages": 1}, [{"date": "2010", "value": 1}]]')
    error = unwrap_err(_provider(_always(200, body)).observations(SERIES, START, END))
    assert error.kind is ErrorKind.BAD_DATA


def test_vintage_request_is_not_found() -> None:
    seen, handler = _counting(b"[]")
    error = unwrap_err(
        _provider(handler).observations(SERIES, START, END, vintage=START)
    )
    assert error.kind is ErrorKind.NOT_FOUND
    assert seen == []


def test_fetch_never_raises_on_transport_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    result = _provider(handler).fetch(
        {
            "op": "observations",
            "series": SERIES,
            "start": "2021-01-01",
            "end": "2023-12-31",
        }
    )
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.UNAVAILABLE


@pytest.mark.live
def test_live_world_bank_smoke() -> None:  # pragma: no cover - skipped in CI
    assert WorldBankProvider().meta(SERIES) is not None
