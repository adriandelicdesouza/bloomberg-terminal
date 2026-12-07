"""EIA v2 adapter tests (issue #82). Mocked HTTP only; no network in CI."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import eia
from platform_data.adapters.eia import EiaProvider, api_key_from_env
from platform_data.archive import RawArchive
from platform_data.provider import ErrorKind, Provider
from platform_data.result import is_err, unwrap, unwrap_err

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
SERIES = "natural-gas/pri/fut/NG.RNGC1.D"
KEY = "TEST-KEY-NOT-REAL"
START = date(2026, 11, 1)
END = date(2026, 11, 30)


def _ok_body(rows: list[dict], total: int | None = None) -> bytes:
    payload = {
        "response": {
            "total": len(rows) if total is None else total,
            "dateFormat": "YYYY-MM-DD",
            "frequency": "daily",
            "data": rows,
        },
        "request": {"command": "/data/", "params": {}},
        "apiVersion": "2.1.10",
    }
    return json.dumps(payload).encode()


ROWS = [
    {
        "period": "2026-11-03",
        "series": "NG.RNGC1.D",
        "value": "3.512",
        "series-description": "x",
        "units": "$/MMBtu",
    },
    {
        "period": "2026-11-02",
        "series": "NG.RNGC1.D",
        "value": "",
        "series-description": "x",
        "units": "$/MMBtu",
    },
    {
        "period": "2026-10-30",
        "series": "NG.RNGC1.D",
        "value": "3.1",
        "series-description": "x",
        "units": "$/MMBtu",
    },
]


def _provider(
    handler: Callable[[httpx.Request], httpx.Response],
    sleeps: list[float] | None = None,
    archive: RawArchive | None = None,
    key: str | None = KEY,
) -> EiaProvider:
    return EiaProvider(
        api_key=key,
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
    assert provider.id == "eia"
    assert provider.terms_checked == date(2026, 12, 7) == eia.TERMS_CHECKED
    assert all(url.startswith("https://www.eia.gov/") for url in eia.TERMS_URLS)


def test_success_parses_rows_keeps_blank_as_unavailable_and_filters_range(
    tmp_path: Path,
) -> None:
    seen, handler = _counting(_ok_body(ROWS))
    archive = RawArchive(tmp_path)
    values = unwrap(
        _provider(handler, archive=archive).observations(SERIES, START, END)
    )
    # 2026-10-30 is outside the requested range and is dropped.
    assert [v.as_of for v in values] == [date(2026, 11, 2), date(2026, 11, 3)]
    by_date = {v.as_of: v for v in values}
    assert by_date[date(2026, 11, 3)].value == Decimal("3.512")
    assert by_date[date(2026, 11, 3)].source == "eia"
    assert by_date[date(2026, 11, 3)].series == "natural-gas/pri/fut/NG.RNGC1.D"
    assert by_date[date(2026, 11, 3)].retrieved_at == NOW
    assert by_date[date(2026, 11, 2)].value is None
    assert "no_value" in by_date[date(2026, 11, 2)].flags
    request = seen[0]
    assert request.url.path == "/v2/natural-gas/pri/fut/data/"
    assert request.url.params["api_key"] == KEY
    assert request.url.params["facets[series][]"] == "NG.RNGC1.D"
    assert request.url.params["data[]"] == "value"


def test_monthly_periods_map_to_first_of_month() -> None:
    rows = [{"period": "2026-11", "value": "2.5"}]
    values = unwrap(
        _provider(_always(200, _ok_body(rows))).observations(SERIES, START, END)
    )
    assert values[0].as_of == date(2026, 11, 1)


def test_pages_until_total_is_reached() -> None:
    first = [{"period": "2026-11-03", "value": "1"}]
    second = [{"period": "2026-11-04", "value": "2"}]
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        offset = int(request.url.params["offset"])
        return httpx.Response(
            200, content=_ok_body(first if offset == 0 else second, total=2)
        )

    values = unwrap(_provider(handler).observations(SERIES, START, END))
    assert len(seen) == 2
    assert [v.as_of.day for v in values] == [3, 4]


def test_not_found_when_no_rows() -> None:
    error = unwrap_err(
        _provider(_always(200, _ok_body([]))).observations(SERIES, START, END)
    )
    assert error.kind is ErrorKind.NOT_FOUND


def test_not_found_for_unknown_route() -> None:
    seen, handler = _counting(b'{"error": "route not found", "code": 404}', status=404)
    error = unwrap_err(_provider(handler).observations(SERIES, START, END))
    assert error.kind is ErrorKind.NOT_FOUND
    assert len(seen) == 1


def test_not_found_for_malformed_series_id_without_http() -> None:
    seen, handler = _counting(_ok_body(ROWS))
    error = unwrap_err(_provider(handler).observations("no-slash-here", START, END))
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


def test_terms_when_key_rejected_is_not_retried() -> None:
    seen, handler = _counting(b'{"error": "API_KEY_INVALID", "code": 403}', status=403)
    error = unwrap_err(_provider(handler).observations(SERIES, START, END))
    assert error.kind is ErrorKind.TERMS
    assert len(seen) == 1
    assert KEY not in error.message


def test_missing_key_makes_no_http_call() -> None:
    seen, handler = _counting(_ok_body(ROWS))
    error = unwrap_err(_provider(handler, key=None).observations(SERIES, START, END))
    assert error.kind is ErrorKind.TERMS
    assert seen == []


def test_bad_data_invalid_json() -> None:
    seen, handler = _counting(b"not json")
    error = unwrap_err(_provider(handler).observations(SERIES, START, END))
    assert error.kind is ErrorKind.BAD_DATA
    assert len(seen) == 1


def test_bad_data_non_numeric_value() -> None:
    rows = [{"period": "2026-11-03", "value": "3.5x"}]
    error = unwrap_err(
        _provider(_always(200, _ok_body(rows))).observations(SERIES, START, END)
    )
    assert error.kind is ErrorKind.BAD_DATA


def test_bad_data_unsupported_period() -> None:
    rows = [{"period": "2026-W44", "value": "1"}]
    error = unwrap_err(
        _provider(_always(200, _ok_body(rows))).observations(SERIES, START, END)
    )
    assert error.kind is ErrorKind.BAD_DATA


def test_bad_data_missing_response_object() -> None:
    error = unwrap_err(
        _provider(_always(200, b'{"data": []}')).observations(SERIES, START, END)
    )
    assert error.kind is ErrorKind.BAD_DATA


def test_vintage_request_is_not_found() -> None:
    seen, handler = _counting(_ok_body(ROWS))
    error = unwrap_err(
        _provider(handler).observations(SERIES, START, END, vintage=START)
    )
    assert error.kind is ErrorKind.NOT_FOUND
    assert seen == []


def test_api_key_is_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EIA_API_KEY", "  ")
    assert api_key_from_env() is None
    monkeypatch.setenv("EIA_API_KEY", KEY)
    assert api_key_from_env() == KEY


def test_fetch_never_raises_on_transport_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    result = _provider(handler).fetch(
        {
            "op": "observations",
            "series": SERIES,
            "start": "2026-11-01",
            "end": "2026-11-30",
        }
    )
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.UNAVAILABLE


@pytest.mark.live
def test_live_eia_smoke() -> None:  # pragma: no cover - skipped in CI
    assert EiaProvider(api_key=api_key_from_env()).meta(SERIES) is not None
