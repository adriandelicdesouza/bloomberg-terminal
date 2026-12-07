"""StatCan WDS adapter tests. Fixtures are hand-written in the documented shape (the
WDS user guide); no network in CI. The live check needs PLATFORM_LIVE_TESTS=1."""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from platform_data.adapters import statcan
from platform_data.adapters.statcan import StatCanProvider
from platform_data.provider import ErrorKind, Provider
from platform_data.result import is_err, unwrap, unwrap_err

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
START = date(2024, 1, 1)
END = date(2024, 6, 30)
VECTOR = "32164132"


def _data_body(points: list[dict]) -> bytes:
    return json.dumps(
        [
            {
                "status": "SUCCESS",
                "object": {
                    "responseStatusCode": 0,
                    "productId": 35100003,
                    "coordinate": "1.1.1.1.1.1.1.1.1.1",
                    "vectorId": int(VECTOR),
                    "vectorDataPoint": points,
                },
            }
        ]
    ).encode()


def _provider(handler) -> StatCanProvider:
    return StatCanProvider(
        transport=httpx.MockTransport(handler), clock=lambda: NOW, sleep=lambda _s: None
    )


def _json_handler(body: bytes, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status, content=body, headers={"content-type": "application/json"}
        )

    return handler


def test_provider_protocol_and_terms() -> None:
    provider = StatCanProvider(transport=httpx.MockTransport(_json_handler(b"[]")))
    assert isinstance(provider, Provider)
    assert provider.id == "statcan_wds"
    assert provider.rate_limit.per_second == 5.0
    assert provider.terms_checked == date(2026, 12, 7)


def test_observations_parse_monthly_values_as_decimal() -> None:
    body = _data_body(
        [
            {"refPer": "2024-01", "value": "123.4", "decimals": 1},
            {"refPer": "2024-02", "value": "125.0", "decimals": 1},
        ]
    )
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        assert request.url.path.endswith("/getDataFromVectorByReferencePeriodRange")
        return httpx.Response(200, content=body)

    result = _provider(handler).observations(VECTOR, START, END)
    values = unwrap(result)
    assert seen["vectorIds"] == VECTOR
    assert seen["startRefPeriod"] == "2024-01-01"
    assert seen["endReferencePeriod"] == "2024-06-30"
    assert [v.as_of for v in values] == [date(2024, 1, 1), date(2024, 2, 1)]
    assert [v.value for v in values] == [Decimal("123.4"), Decimal("125.0")]
    assert all(v.source == "statcan_wds" and v.series == VECTOR for v in values)
    assert all(v.retrieved_at == NOW for v in values)


def test_annual_and_daily_reference_periods() -> None:
    body = _data_body(
        [
            {"refPer": "2023", "value": "1"},
            {"refPer": "2024-03-15", "value": "2"},
        ]
    )
    values = unwrap(_provider(_json_handler(body)).observations(VECTOR, START, END))
    assert [v.as_of for v in values] == [date(2023, 1, 1), date(2024, 3, 15)]


def test_null_value_is_kept_as_no_value_not_filled() -> None:
    body = _data_body([{"refPer": "2024-01", "value": None}])
    (obs,) = unwrap(_provider(_json_handler(body)).observations(VECTOR, START, END))
    assert obs.value is None
    assert "no_value" in obs.flags


def test_vintage_request_is_rejected() -> None:
    result = _provider(_json_handler(b"[]")).observations(
        VECTOR, START, END, vintage=date(2024, 2, 1)
    )
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


def test_invalid_vector_id_is_not_found() -> None:
    result = _provider(_json_handler(b"[]")).fetch(
        {
            "op": "observations",
            "series": "../x",
            "start": "2024-01-01",
            "end": "2024-02-01",
        }
    )
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


def test_failed_status_is_bad_data() -> None:
    body = json.dumps([{"status": "FAILED", "object": "vector not found"}]).encode()
    result = _provider(_json_handler(body)).observations(VECTOR, START, END)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_http_429_is_rate_limited_and_500_is_unavailable() -> None:
    rate = _provider(_json_handler(b"", status=429)).observations(VECTOR, START, END)
    down = _provider(_json_handler(b"", status=503)).observations(VECTOR, START, END)
    assert unwrap_err(rate).kind is ErrorKind.RATE_LIMITED
    assert unwrap_err(down).kind is ErrorKind.UNAVAILABLE


def test_bad_refperiod_is_bad_data() -> None:
    body = _data_body([{"refPer": "January 2024", "value": "1"}])
    result = _provider(_json_handler(body)).observations(VECTOR, START, END)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_metadata_uses_series_info_endpoint() -> None:
    body = json.dumps(
        [
            {
                "status": "SUCCESS",
                "object": {
                    "vectorId": int(VECTOR),
                    "SeriesTitleEn": "CPI, all-items",
                    "frequencyCode": 1,
                    "scalarFactorCode": 0,
                    "memberUomCode": 223,
                },
            }
        ]
    ).encode()
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        assert json.loads(request.content) == [{"vectorId": int(VECTOR)}]
        return httpx.Response(200, content=body)

    (obs,) = unwrap(_provider(handler).meta(VECTOR))
    assert calls == [("POST", "/t1/wds/rest/getSeriesInfoFromVector")]
    assert obs.value is None
    assert "meta_only" in obs.flags


@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live StatCan test; needs PLATFORM_LIVE_TESTS=1 and StatCan access",
)
def test_live_vector_returns_values() -> None:
    provider = StatCanProvider()
    values = unwrap(provider.observations(VECTOR, date(2023, 1, 1), date(2023, 12, 31)))
    assert values
    assert all(v.source == "statcan_wds" for v in values)


def test_module_exports_terms_urls() -> None:
    assert all(url.startswith("https://") for url in statcan.TERMS_URLS)
