"""ECB adapter tests. Fixtures are hand-written in the documented SDMX-JSON shape; no
network in CI. The live check needs PLATFORM_LIVE_TESTS=1."""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from platform_data.adapters import ecb
from platform_data.adapters.ecb import EcbProvider
from platform_data.provider import ErrorKind, Provider
from platform_data.result import is_err, unwrap, unwrap_err

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
SERIES = "EXR/D.USD.EUR.SP00.A"
START = date(2024, 1, 1)
END = date(2024, 12, 31)


def _body(periods: list[str], values: list[str | None]) -> bytes:
    observations = {str(i): [v] for i, v in enumerate(values)}
    return json.dumps(
        {
            "structure": {
                "dimensions": {
                    "observation": [{"values": [{"id": p} for p in periods]}]
                }
            },
            "dataSets": [{"series": {"0:0:0:0:0": {"observations": observations}}}],
        }
    ).encode()


def _provider(handler) -> EcbProvider:
    return EcbProvider(
        transport=httpx.MockTransport(handler), clock=lambda: NOW, sleep=lambda _s: None
    )


def _respond(body: bytes, status: int = 200):
    return lambda request: httpx.Response(status, content=body)


def test_provider_protocol_terms_and_attribution() -> None:
    provider = EcbProvider(transport=httpx.MockTransport(_respond(b"{}")))
    assert isinstance(provider, Provider)
    assert provider.id == "ecb"
    assert ecb.ATTRIBUTION_NOTICE == "Source: ECB statistics."


def test_daily_values_parse_as_decimal_and_request_the_range() -> None:
    body = _body(["2024-01-02", "2024-01-03"], ["1.0934", "1.0941"])
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        assert request.url.path.endswith("/service/data/EXR/D.USD.EUR.SP00.A")
        return httpx.Response(200, content=body)

    values = unwrap(_provider(handler).observations(SERIES, START, END))
    assert seen["format"] == "jsondata"
    assert seen["startPeriod"] == "2024-01-01" and seen["endPeriod"] == "2024-12-31"
    assert [v.as_of for v in values] == [date(2024, 1, 2), date(2024, 1, 3)]
    assert [v.value for v in values] == [Decimal("1.0934"), Decimal("1.0941")]


def test_quarterly_and_monthly_periods() -> None:
    body = _body(["2024-Q1", "2024-03"], ["5", "6"])
    values = unwrap(_provider(_respond(body)).observations("ICP/Q.X", START, END))
    assert [v.as_of for v in values] == [date(2024, 1, 1), date(2024, 3, 1)]


def test_missing_value_is_none_not_filled() -> None:
    body = _body(["2024-01-02"], [None])
    (obs,) = unwrap(_provider(_respond(body)).observations(SERIES, START, END))
    assert obs.value is None and "no_value" in obs.flags


def test_multiple_series_in_one_response_is_bad_data() -> None:
    body = json.dumps(
        {
            "structure": {
                "dimensions": {"observation": [{"values": [{"id": "2024-01-02"}]}]}
            },
            "dataSets": [
                {"series": {"a": {"observations": {}}, "b": {"observations": {}}}}
            ],
        }
    ).encode()
    result = _provider(_respond(body)).observations(SERIES, START, END)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_404_is_not_found_and_429_is_rate_limited() -> None:
    missing = _provider(_respond(b"", 404)).observations(SERIES, START, END)
    limited = _provider(_respond(b"", 429)).observations(SERIES, START, END)
    assert unwrap_err(missing).kind is ErrorKind.NOT_FOUND
    assert unwrap_err(limited).kind is ErrorKind.RATE_LIMITED


def test_vintage_is_rejected() -> None:
    result = _provider(_respond(_body([], []))).observations(
        SERIES, START, END, vintage=date(2024, 2, 1)
    )
    assert is_err(result)


@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live ECB test; needs PLATFORM_LIVE_TESTS=1 and ECB access",
)
def test_live_daily_rates() -> None:
    values = unwrap(
        EcbProvider().observations(SERIES, date(2023, 1, 1), date(2023, 1, 31))
    )
    assert values and all(v.source == "ecb" for v in values)
