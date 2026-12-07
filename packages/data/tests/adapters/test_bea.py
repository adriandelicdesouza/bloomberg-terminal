"""BEA adapter tests. Fixtures are hand-written in the documented BEA user guide
shape; no network in CI. The live check needs PLATFORM_LIVE_TESTS=1 and BEA_USER_ID."""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from platform_data.adapters import bea
from platform_data.adapters.bea import BeaProvider
from platform_data.provider import ErrorKind, Provider
from platform_data.result import is_err, unwrap, unwrap_err

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
SERIES = "NIPA/T10101/1/Q"
START = date(2024, 1, 1)
END = date(2024, 12, 31)


def _body(rows: list[dict]) -> bytes:
    return json.dumps({"BEAAPI": {"Results": {"Data": rows}}}).encode()


def _provider(handler, user_id: str | None = "test-id") -> BeaProvider:
    return BeaProvider(
        user_id=user_id,
        transport=httpx.MockTransport(handler),
        clock=lambda: NOW,
        sleep=lambda _s: None,
    )


def _respond(body: bytes, status: int = 200):
    return lambda request: httpx.Response(status, content=body)


def test_provider_protocol_terms_and_attribution() -> None:
    provider = BeaProvider(user_id="x", transport=httpx.MockTransport(_respond(b"{}")))
    assert isinstance(provider, Provider)
    assert provider.id == "bea"
    assert provider.rate_limit.per_second == 1.0
    assert "not endorsed" in bea.ATTRIBUTION_NOTICE


def test_quarterly_values_with_commas_parse_as_decimal() -> None:
    body = _body(
        [
            {"TimePeriod": "2024Q1", "DataValue": "21,000.5"},
            {"TimePeriod": "2024Q2", "DataValue": "21,250.0"},
        ]
    )
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        return httpx.Response(200, content=body)

    values = unwrap(_provider(handler).observations(SERIES, START, END))
    assert seen["method"] == "GetData" and seen["Frequency"] == "Q"
    assert seen["UserID"] == "test-id"
    assert [v.as_of for v in values] == [date(2024, 1, 1), date(2024, 4, 1)]
    assert [v.value for v in values] == [Decimal("21000.5"), Decimal("21250.0")]


def test_suppressed_cells_are_none_not_filled() -> None:
    body = _body([{"TimePeriod": "2024", "DataValue": "(NA)"}])
    (obs,) = unwrap(
        _provider(_respond(body)).observations("NIPA/T10101/1/A", START, END)
    )
    assert obs.value is None and "no_value" in obs.flags


def test_rows_outside_the_range_are_dropped() -> None:
    body = _body(
        [
            {"TimePeriod": "2023Q4", "DataValue": "1"},
            {"TimePeriod": "2024Q1", "DataValue": "2"},
        ]
    )
    values = unwrap(_provider(_respond(body)).observations(SERIES, START, END))
    assert [v.as_of for v in values] == [date(2024, 1, 1)]


def test_api_error_is_bad_data() -> None:
    body = json.dumps(
        {"BEAAPI": {"Results": {"Error": {"APIErrorDescription": "invalid UserID"}}}}
    ).encode()
    result = _provider(_respond(body)).observations(SERIES, START, END)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_missing_user_id_is_refused_before_any_request() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, content=_body([]))

    result = _provider(handler, user_id=None).observations(SERIES, START, END)
    assert unwrap_err(result).kind is ErrorKind.TERMS
    assert calls == []


def test_vintage_and_bad_key_are_rejected() -> None:
    provider = _provider(_respond(_body([])))
    assert is_err(provider.observations(SERIES, START, END, vintage=date(2024, 2, 1)))
    bad = provider.fetch(
        {
            "op": "observations",
            "series": "NIPA/T1",
            "start": "2024-01-01",
            "end": "2024-02-01",
        }
    )
    assert unwrap_err(bad).kind is ErrorKind.NOT_FOUND


def test_429_and_500_map_to_rate_limit_and_unavailable() -> None:
    rate = _provider(_respond(b"", 429)).observations(SERIES, START, END)
    down = _provider(_respond(b"", 503)).observations(SERIES, START, END)
    assert unwrap_err(rate).kind is ErrorKind.RATE_LIMITED
    assert unwrap_err(down).kind is ErrorKind.UNAVAILABLE


@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1" or not os.environ.get("BEA_USER_ID"),
    reason="live BEA test; needs PLATFORM_LIVE_TESTS=1, BEA_USER_ID and BEA access",
)
def test_live_quarterly_values() -> None:
    values = unwrap(
        BeaProvider().observations(SERIES, date(2023, 1, 1), date(2023, 12, 31))
    )
    assert values and all(v.source == "bea" for v in values)
