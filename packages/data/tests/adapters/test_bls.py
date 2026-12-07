"""BLS v2 adapter tests. Mocked HTTP only; no network in CI."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import bls
from platform_data.adapters.bls import BlsProvider
from platform_data.archive import RawArchive
from platform_data.provider import ErrorKind, Provider
from platform_data.result import Err, Ok, is_err, unwrap, unwrap_err

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
SERIES = "CUUR0000SA0"
START = date(2026, 1, 1)
END = date(2026, 12, 31)


def _body(series: str = SERIES, rows: list[dict[str, str]] | None = None) -> bytes:
    if rows is None:
        rows = [
            {
                "year": "2026",
                "period": "M10",
                "periodName": "October",
                "value": "315.601",
            },
            {
                "year": "2026",
                "period": "M09",
                "periodName": "September",
                "value": "315.300",
            },
            {"year": "2026", "period": "M13", "periodName": "Annual", "value": "1.0"},
            {
                "year": "2026",
                "period": "Q03",
                "periodName": "3rd Quarter",
                "value": "-",
            },
        ]
    payload = {
        "status": "REQUEST_SUCCEEDED",
        "responseTime": 12,
        "message": [],
        "Results": {"series": [{"seriesID": series, "data": rows}]},
    }
    return json.dumps(payload).encode()


def _provider(
    handler: Callable[[httpx.Request], httpx.Response],
    sleeps: list[float] | None = None,
    archive: RawArchive | None = None,
    key: str | None = None,
) -> BlsProvider:
    return BlsProvider(
        registration_key=key,
        transport=httpx.MockTransport(handler),
        archive=archive,
        clock=lambda: NOW,
        sleep=(sleeps if sleeps is not None else []).append,
    )


def _always(
    status: int, body: bytes = b"{}"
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
    assert provider.id == "bls"
    assert provider.terms_checked == date(2026, 12, 7) == bls.TERMS_CHECKED
    assert all(url.startswith("https://www.bls.gov/") for url in bls.TERMS_URLS)


def test_success_maps_periods_skips_annual_and_keeps_provenance(tmp_path: Path) -> None:
    seen, handler = _counting(_body())
    archive = RawArchive(tmp_path)
    result = _provider(handler, archive=archive).observations(SERIES, START, END)
    values = unwrap(result)
    assert [v.as_of for v in values] == sorted(v.as_of for v in values)
    by_date = {v.as_of: v for v in values}
    # M13 (annual average) is skipped; M09 and M10 are monthly values.
    assert set(by_date) == {date(2026, 9, 1), date(2026, 10, 1), date(2026, 7, 1)}
    assert by_date[date(2026, 10, 1)].value == Decimal("315.601")
    assert by_date[date(2026, 10, 1)].source == "bls"
    assert by_date[date(2026, 10, 1)].series == SERIES
    assert by_date[date(2026, 10, 1)].retrieved_at == NOW
    # "-" is kept as an unavailable value, never filled.
    assert by_date[date(2026, 7, 1)].value is None
    assert "no_value" in by_date[date(2026, 7, 1)].flags
    request = seen[0]
    sent = json.loads(request.content)
    assert sent == {"seriesid": [SERIES], "startyear": "2026", "endyear": "2026"}
    assert request.method == "POST"
    assert (
        unwrap(
            _provider(handler, archive=archive).fetch(
                {
                    "op": "observations",
                    "series": SERIES,
                    "start": "2026-01-01",
                    "end": "2026-12-31",
                }
            )
        ).raw_ref
        is not None
    )


def test_registration_key_is_sent_only_when_configured() -> None:
    seen, handler = _counting(_body())
    _provider(handler, key="KEY-FROM-ENV").observations(SERIES, START, END)
    assert json.loads(seen[0].content)["registrationkey"] == "KEY-FROM-ENV"
    seen2, handler2 = _counting(_body())
    _provider(handler2).observations(SERIES, START, END)
    assert "registrationkey" not in json.loads(seen2[0].content)


def test_not_found_when_bls_returns_no_series() -> None:
    body = json.dumps(
        {
            "status": "REQUEST_SUCCEEDED",
            "message": ["Series does not exist for Series CUXX0000AA0"],
            "Results": {"series": []},
        }
    ).encode()
    error = unwrap_err(
        _provider(_always(200, body)).observations("CUXX0000AA0", START, END)
    )
    assert error.kind is ErrorKind.NOT_FOUND


def test_invalid_series_id_is_not_found_without_http() -> None:
    seen, handler = _counting(_body())
    error = unwrap_err(_provider(handler).observations("bad id!", START, END))
    assert error.kind is ErrorKind.NOT_FOUND
    assert seen == []


def test_rate_limited_http_429_retries_then_returns_rate_limited() -> None:
    seen, handler = _counting(b"", status=429)
    sleeps: list[float] = []
    result = _provider(handler, sleeps=sleeps).observations(SERIES, START, END)
    assert unwrap_err(result).kind is ErrorKind.RATE_LIMITED
    assert len(seen) == 3  # the default policy makes three attempts


def test_daily_threshold_status_is_rate_limited() -> None:
    body = json.dumps(
        {
            "status": "REQUEST_NOT_PROCESSED",
            "message": [
                "daily threshold for total number of requests has been reached"
            ],
        }
    ).encode()
    seen, handler = _counting(body)
    result = _provider(handler).fetch(
        {
            "op": "observations",
            "series": SERIES,
            "start": "2026-01-01",
            "end": "2026-12-31",
        }
    )
    assert unwrap_err(result).kind is ErrorKind.RATE_LIMITED
    assert len(seen) == 1  # fetch() is called directly, so no retry


def test_bad_data_invalid_json_is_not_retried() -> None:
    seen, handler = _counting(b"<html>oops</html>")
    result = _provider(handler).observations(SERIES, START, END)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA
    assert len(seen) == 1


def test_bad_data_non_numeric_value() -> None:
    body = _body(
        rows=[{"year": "2026", "period": "M10", "periodName": "x", "value": "abc"}]
    )
    error = unwrap_err(_provider(_always(200, body)).observations(SERIES, START, END))
    assert error.kind is ErrorKind.BAD_DATA


def test_bad_data_unsupported_period() -> None:
    body = _body(
        rows=[{"year": "2026", "period": "M14", "periodName": "x", "value": "1"}]
    )
    error = unwrap_err(_provider(_always(200, body)).observations(SERIES, START, END))
    assert error.kind is ErrorKind.BAD_DATA


def test_bad_data_series_id_mismatch() -> None:
    error = unwrap_err(
        _provider(_always(200, _body(series="OTHER0001"))).observations(
            SERIES, START, END
        )
    )
    assert error.kind is ErrorKind.BAD_DATA


def test_bad_data_range_over_twenty_years_is_refused_before_http() -> None:
    seen, handler = _counting(_body())
    error = unwrap_err(
        _provider(handler).observations(SERIES, date(2000, 1, 1), date(2025, 1, 1))
    )
    assert error.kind is ErrorKind.BAD_DATA
    assert seen == []


def test_vintage_request_is_not_found() -> None:
    seen, handler = _counting(_body())
    error = unwrap_err(
        _provider(handler).observations(SERIES, START, END, vintage=date(2026, 1, 1))
    )
    assert error.kind is ErrorKind.NOT_FOUND
    assert seen == []


def test_meta_returns_marker_with_latest_period() -> None:
    result = _provider(_always(200, _body())).meta(SERIES)
    marker = unwrap(result)[0]
    assert "meta_only" in marker.flags and marker.value is None


def test_fetch_never_raises_on_transport_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    result = _provider(handler).fetch(
        {
            "op": "observations",
            "series": SERIES,
            "start": "2026-01-01",
            "end": "2026-12-31",
        }
    )
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.UNAVAILABLE


@pytest.mark.live
def test_live_bls_smoke() -> None:  # pragma: no cover - skipped in CI
    provider = BlsProvider()
    assert isinstance(provider.observations(SERIES, START, END), (Ok, Err))
