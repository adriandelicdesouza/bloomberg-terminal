"""Tests for the OpenFIGI identifier adapter (issue #94). MockTransport only."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from platform_data.adapters.openfigi import (
    API_KEY_HEADER,
    FLAG_AMBIGUOUS,
    FLAG_JOB_ERROR,
    FLAG_NOT_FOUND,
    TERMS_CHECKED,
    TERMS_URLS,
    OpenFigiSource,
    load_api_key,
)
from platform_data.provider import ErrorKind, Provider, RateLimit
from platform_data.result import Err, Ok
from platform_data.retry import RetryPolicy

FIXTURES = Path(__file__).parent / "fixtures" / "openfigi"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _source(
    handler: Callable[[httpx.Request], httpx.Response], api_key: str | None = None
) -> OpenFigiSource:
    return OpenFigiSource(
        api_key,
        transport=httpx.MockTransport(handler),
        sleep=lambda _s: None,
        now=lambda: NOW,
        retry_policy=RetryPolicy(attempts=3, base_delay=0.0),
    )


def _respond(
    body: bytes, status: int = 200
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status, content=body, headers={"content-type": "application/json"}
        )

    return handler


def test_satisfies_provider_protocol_and_records_terms() -> None:
    source = _source(_respond(b"[]"))
    assert isinstance(source, Provider)
    assert source.id == "openfigi"
    assert source.terms_checked == TERMS_CHECKED
    assert TERMS_URLS and all(url.startswith("https://") for url in TERMS_URLS)


def test_success_with_per_job_error_is_not_a_request_failure() -> None:
    source = _source(_respond(_fixture("mapping_success_and_job_error.json")))
    result = source.map([("TICKER", "IBM"), ("ID_ISIN", "XX0000000000")])
    assert isinstance(result, Ok)
    ibm, bad = result.value
    assert ibm.figi == "BBG000BLNNH6"
    assert ibm.matches[0].ticker == "IBM"
    assert ibm.matches[0].exch_code == "US"
    assert ibm.matches[0].share_class_figi == "BBG001S5S399"
    assert ibm.flags == frozenset()
    assert ibm.source == "openfigi"
    assert ibm.as_of == NOW.date()
    assert ibm.retrieved_at == NOW
    assert bad.figi is None
    assert FLAG_JOB_ERROR in bad.flags


def test_not_found_returns_unmapped_mapping_with_flag() -> None:
    source = _source(_respond(_fixture("mapping_not_found.json")))
    result = source.map([("TICKER", "ZZQXQWV9")])
    assert isinstance(result, Ok)
    (mapping,) = result.value
    assert mapping.matches == ()
    assert mapping.figi is None
    assert mapping.flags == frozenset({FLAG_NOT_FOUND})


def test_ambiguous_match_is_flagged_not_dropped() -> None:
    body = json.dumps(
        [{"data": [{"figi": "BBG000000001"}, {"figi": "BBG000000002"}]}]
    ).encode()
    result = _source(_respond(body)).map(["ABC"])
    assert isinstance(result, Ok)
    (mapping,) = result.value
    assert len(mapping.matches) == 2
    assert FLAG_AMBIGUOUS in mapping.flags


def test_rate_limited_after_retries_returns_err() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "60"})

    result = _source(handler).map(["IBM"])
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.RATE_LIMITED
    assert len(calls) == 3


def test_server_error_is_unavailable_and_retried() -> None:
    result = _source(_respond(b"", status=503)).map(["IBM"])
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.UNAVAILABLE


def test_refused_access_is_terms_and_not_retried() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(403)

    result = _source(handler).map(["IBM"])
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.TERMS
    assert len(calls) == 1


def test_bad_data_non_json_is_err() -> None:
    result = _source(_respond(b"<html>oops</html>")).map(["IBM"])
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_bad_data_length_mismatch_is_err() -> None:
    result = _source(_respond(b"[]")).map(["IBM"])
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_bad_data_wrong_entry_type_is_err() -> None:
    result = _source(_respond(b'["nope"]')).map(["IBM"])
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_keyless_mode_has_no_key_header_and_low_limits() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[{"warning": "No identifier found."}])

    source = _source(handler)
    assert source.mode == "keyless"
    assert source.jobs_per_request == 10
    assert source.rate_limit == RateLimit(per_second=25 / 60)
    assert isinstance(source.map(["IBM"]), Ok)
    assert API_KEY_HEADER not in seen[0].headers
    assert seen[0].url.path == "/v3/mapping"


def test_keyed_mode_sends_header_and_higher_limits() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[{"warning": "No identifier found."}])

    source = _source(handler, api_key="test-key-not-real")
    assert source.mode == "keyed"
    assert source.jobs_per_request == 100
    assert source.rate_limit == RateLimit(per_second=250 / 60)
    source.map(["IBM"])
    assert seen[0].headers[API_KEY_HEADER] == "test-key-not-real"


def test_batches_split_to_jobs_per_request() -> None:
    sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        jobs = json.loads(request.content)
        sizes.append(len(jobs))
        return httpx.Response(
            200, json=[{"warning": "No identifier found."}] * len(jobs)
        )

    result = _source(handler).map([f"T{i}" for i in range(25)])
    assert isinstance(result, Ok)
    assert len(result.value) == 25
    assert sizes == [10, 10, 5]


def test_load_api_key_prefers_env_then_file_then_none(tmp_path: Path) -> None:
    secret = tmp_path / "openfigi.key"
    assert load_api_key({}, None) is None
    secret.write_text("file-key-not-real\n", encoding="utf-8")
    assert load_api_key({}, secret) == "file-key-not-real"
    assert (
        load_api_key({"OPENFIGI_API_KEY": "env-key-not-real"}, secret)
        == "env-key-not-real"
    )


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live network test; set PLATFORM_LIVE_TESTS=1 to run",
)
def test_live_ibm_maps_to_figi() -> None:
    with OpenFigiSource(os.environ.get("OPENFIGI_API_KEY") or None) as source:
        result = source.map([("TICKER", "IBM")])
    assert isinstance(result, Ok)
    assert result.value[0].figi is not None


def test_fetch_provider_view_carries_figi_in_meta() -> None:
    first_only = json.dumps(
        json.loads(_fixture("mapping_success_and_job_error.json"))[:1]
    )
    source = _source(_respond(first_only.encode()))
    result = source.fetch({"idType": "TICKER", "idValue": "IBM", "exchCode": "US"})
    assert isinstance(result, Ok)
    assert result.value.meta["figi"] == "BBG000BLNNH6"
    (obs,) = result.value.values
    assert obs.value is None and obs.source == "openfigi"


def test_fetch_unmapped_is_ok_with_flag_and_no_figi() -> None:
    source = _source(_respond(_fixture("mapping_not_found.json")))
    result = source.fetch({"idType": "TICKER", "idValue": "ZZQXQWV9"})
    assert isinstance(result, Ok)
    assert "figi" not in result.value.meta
    assert FLAG_NOT_FOUND in result.value.values[0].flags
