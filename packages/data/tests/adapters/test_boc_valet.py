"""Bank of Canada Valet adapter tests. Recorded responses only; no network in CI."""

from __future__ import annotations

import json
import os
import random
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import boc_valet
from platform_data.adapters.boc_valet import BocValetProvider
from platform_data.archive import RawArchive
from platform_data.provider import ErrorKind, Provider
from platform_data.result import Err, Ok, is_err, unwrap, unwrap_err
from platform_data.retry import call_with_retry

FIXTURES = Path(__file__).parent / "fixtures" / "boc_valet"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
START = date(2026, 11, 2)
END = date(2026, 11, 4)


def _json_fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _provider(
    handler, archive: RawArchive | None = None, sleeps: list[float] | None = None
) -> BocValetProvider:
    sink = sleeps if sleeps is not None else []
    return BocValetProvider(
        transport=httpx.MockTransport(handler),
        archive=archive,
        clock=lambda: NOW,
        sleep=sink.append,
    )


def _respond(status: int, body: bytes = b"", content_type: str = "application/json"):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status, content=body, headers={"content-type": content_type}
        )

    return handler


def _obs_handler(body: bytes, status: int = 200):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, content=body)

    handler.seen = seen  # type: ignore[attr-defined]
    return handler


def test_provider_protocol_and_terms_metadata() -> None:
    provider = _provider(_respond(200, b"{}"))
    assert isinstance(provider, Provider)
    assert provider.id == "boc_valet"
    assert provider.terms_checked == date(2026, 12, 6) == boc_valet.TERMS_CHECKED
    assert provider.rate_limit.per_second == 1.0
    assert all(
        url.startswith("https://www.bankofcanada.ca/") for url in boc_valet.TERMS_URLS
    )


def test_observations_success_parses_decimals_with_provenance(tmp_path: Path) -> None:
    handler = _obs_handler(_json_fixture("observations_ok.json"))
    archive = RawArchive(tmp_path)
    result = _provider(handler, archive=archive).fetch(
        {
            "op": "observations",
            "series": "V39079",
            "start": "2026-11-02",
            "end": "2026-11-04",
        }
    )
    assert isinstance(result, Ok)
    payload = result.value
    assert len(payload.values) == 5
    first = payload.values[0]
    assert first.source == "boc_valet"
    assert first.series == "V39079"
    assert first.as_of == date(2026, 11, 2)
    assert first.value == Decimal("2.50")
    assert first.retrieved_at == NOW
    assert first.vintage is None
    assert first.flags == frozenset()
    assert payload.raw_ref is not None and payload.raw_ref.startswith("boc_valet/")
    assert (tmp_path / payload.raw_ref).exists()

    sent = handler.seen[0].url.params  # type: ignore[attr-defined]
    assert sent["start_date"] == "2026-11-02" and sent["end_date"] == "2026-11-04"
    assert handler.seen[0].headers["user-agent"].startswith("platform-data/")  # type: ignore[attr-defined]


def test_domain_observations_returns_sequence() -> None:
    provider = _provider(_obs_handler(_json_fixture("observations_ok.json")))
    rows = unwrap(provider.observations("V39079", START, END))
    assert [r.as_of for r in rows][:2] == [date(2026, 11, 2), date(2026, 11, 3)]
    assert all(isinstance(r.value, Decimal) for r in rows)


def test_domain_observations_rejects_vintage() -> None:
    provider = _provider(_obs_handler(_json_fixture("observations_ok.json")))
    result = provider.observations("V39079", START, END, vintage=date(2026, 11, 5))
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


def test_meta_success_returns_label_and_unit_in_payload() -> None:
    provider = _provider(_obs_handler(_json_fixture("series_ok.json")))
    result = provider.fetch({"op": "meta", "series": "V39079"})
    assert isinstance(result, Ok)
    assert result.value.meta["unit"] == "Percent"
    assert result.value.meta["frequency"] == "Business daily"
    assert "overnight" in result.value.meta["label"].lower()
    assert result.value.values[0].flags == frozenset({"meta_only"})
    assert result.value.values[0].value is None


def test_domain_meta_returns_observation() -> None:
    provider = _provider(_obs_handler(_json_fixture("series_ok.json")))
    (obs,) = unwrap(provider.meta("V39079"))
    assert obs.series == "V39079" and obs.value is None and obs.retrieved_at == NOW


def test_not_found_is_err_and_not_retried() -> None:
    handler = _obs_handler(_json_fixture("observations_not_found.json"), status=404)
    provider = _provider(handler)
    result = provider.fetch(
        {
            "op": "observations",
            "series": "NOPE_XYZ",
            "start": "2026-11-02",
            "end": "2026-11-04",
        }
    )
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.NOT_FOUND
    assert not result.error.retryable
    assert "not found" in result.error.message

    sleeps: list[float] = []
    attempts = 0

    def op():
        nonlocal attempts
        attempts += 1
        return provider.fetch({"op": "meta", "series": "NOPE_XYZ"})

    call_with_retry(op, sleep=sleeps.append, rng=random.Random(0))
    assert attempts == 1 and sleeps == []


def test_rate_limited_is_retried_then_returned() -> None:
    provider = _provider(_respond(429, b""))
    attempts = 0

    def op():
        nonlocal attempts
        attempts += 1
        return provider.fetch({"op": "meta", "series": "V39079"})

    sleeps: list[float] = []
    result = call_with_retry(op, sleep=sleeps.append, rng=random.Random(0))
    assert attempts == 3 and len(sleeps) == 2
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.RATE_LIMITED and result.error.retryable


def test_server_error_and_network_failure_are_unavailable() -> None:
    result = _provider(_respond(503, b"")).fetch({"op": "meta", "series": "V39079"})
    assert isinstance(result, Err) and result.error.kind is ErrorKind.UNAVAILABLE

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    result = _provider(boom).fetch({"op": "meta", "series": "V39079"})
    assert isinstance(result, Err) and result.error.kind is ErrorKind.UNAVAILABLE


def test_bad_data_invalid_json() -> None:
    result = _provider(_respond(200, b"<html>not json</html>")).fetch(
        {"op": "meta", "series": "V39079"}
    )
    assert isinstance(result, Err) and result.error.kind is ErrorKind.BAD_DATA


def test_bad_data_non_numeric_value() -> None:
    body = json.dumps(
        {"observations": [{"d": "2026-11-02", "V39079": {"v": "n/a"}}]}
    ).encode()
    result = _provider(_obs_handler(body)).fetch(
        {
            "op": "observations",
            "series": "V39079",
            "start": "2026-11-02",
            "end": "2026-11-02",
        }
    )
    assert isinstance(result, Err) and result.error.kind is ErrorKind.BAD_DATA


def test_bad_data_missing_observations_key_and_bad_date() -> None:
    provider = _provider(_obs_handler(b'{"seriesDetail": {}}'))
    result = provider.fetch(
        {
            "op": "observations",
            "series": "V39079",
            "start": "2026-11-02",
            "end": "2026-11-02",
        }
    )
    assert isinstance(result, Err) and result.error.kind is ErrorKind.BAD_DATA

    body = json.dumps(
        {"observations": [{"d": "2026-13-45", "V39079": {"v": "1"}}]}
    ).encode()
    result = _provider(_obs_handler(body)).fetch(
        {
            "op": "observations",
            "series": "V39079",
            "start": "2026-11-02",
            "end": "2026-11-02",
        }
    )
    assert isinstance(result, Err) and result.error.kind is ErrorKind.BAD_DATA


def test_missing_value_is_none_not_filled() -> None:
    body = json.dumps(
        {
            "observations": [
                {"d": "2026-11-02"},
                {"d": "2026-11-03", "V39079": {"v": "2.25"}},
            ]
        }
    ).encode()
    result = _provider(_obs_handler(body)).fetch(
        {
            "op": "observations",
            "series": "V39079",
            "start": "2026-11-02",
            "end": "2026-11-03",
        }
    )
    assert isinstance(result, Ok)
    gap, filled = result.value.values
    assert gap.value is None and gap.flags == frozenset({"no_value"})
    assert filled.value == Decimal("2.25")


def test_invalid_requests_return_err_without_network() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=b"{}")

    provider = _provider(handler)
    assert isinstance(provider.fetch({"op": "meta", "series": "bad/../x"}), Err)
    bad_dates = {
        "op": "observations",
        "series": "V39079",
        "start": "yesterday",
        "end": "x",
    }
    assert isinstance(provider.fetch(bad_dates), Err)
    reversed_range = {
        "op": "observations",
        "series": "V39079",
        "start": "2026-11-05",
        "end": "2026-11-02",
    }
    assert isinstance(provider.fetch(reversed_range), Err)
    assert isinstance(provider.fetch({"op": "nope", "series": "V39079"}), Err)
    assert calls == []


def test_rate_limiter_spaces_requests() -> None:
    sleeps: list[float] = []
    provider = _provider(_obs_handler(_json_fixture("series_ok.json")), sleeps=sleeps)
    provider.fetch({"op": "meta", "series": "V39079"})
    provider.fetch({"op": "meta", "series": "V39079"})
    assert len(sleeps) == 1 and 0 < sleeps[0] <= 1.0


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live test; set PLATFORM_LIVE_TESTS=1 to run",
)
def test_live_policy_rate() -> None:  # pragma: no cover - manual only
    provider = BocValetProvider()
    result = provider.fetch(
        {
            "op": "observations",
            "series": "V39079",
            "start": "2026-11-01",
            "end": "2026-11-30",
        }
    )
    assert isinstance(result, Ok)
    assert result.value.values
