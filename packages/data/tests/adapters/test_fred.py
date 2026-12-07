"""FRED adapter tests (issue #75). Recorded responses only; no network.

Fixtures under ``fixtures/fred``: ``csv_dgs10_ok.csv`` is a trimmed real response
(captured via WebFetch of fredgraph.csv on 2026-12-06). The API fixtures and the
error bodies are hand-built from the documented response format.
"""

from __future__ import annotations

import os
import random
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import fred
from platform_data.adapters.fred import FredProvider, load_api_key
from platform_data.archive import RawArchive
from platform_data.provider import ErrorKind, Provider, RateLimit
from platform_data.ratelimit import RateLimiter
from platform_data.result import is_ok, unwrap, unwrap_err
from platform_data.retry import call_with_retry

FIXTURES = Path(__file__).parent / "fixtures" / "fred"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
KEY = "test-key-0000"


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _provider(handler, *, api_key=None, archive=None) -> FredProvider:
    return FredProvider(
        api_key=api_key,
        transport=httpx.MockTransport(handler),
        archive=archive,
        clock=lambda: NOW,
        limiter=RateLimiter(
            RateLimit(per_second=1000), clock=lambda: 0.0, sleep=lambda _: None
        ),
    )


def _no_network(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"unexpected network call to {request.url}")


# ------------------------------------------------------------ protocol and terms


def test_provider_satisfies_protocol_and_records_terms() -> None:
    provider = _provider(_no_network)
    assert isinstance(provider, Provider)
    assert provider.id == "fred"
    assert provider.terms_checked == date(2026, 12, 6)
    assert provider.rate_limit == RateLimit(per_second=1.0)
    assert fred.TERMS_URLS and all(u.startswith("https://") for u in fred.TERMS_URLS)


# ------------------------------------------------------------ keyless CSV


def test_csv_success_parses_values_provenance_and_missing_flag() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=_fixture("csv_dgs10_ok.csv"))

    provider = _provider(handler)
    payload = unwrap(
        provider.fetch(
            {"series_id": "DGS10", "start": "1962-01-02", "end": "1962-02-15"}
        )
    )
    assert seen[0].url.path == "/graph/fredgraph.csv"
    assert seen[0].url.params["id"] == "DGS10"
    assert seen[0].url.params["cosd"] == "1962-01-02"
    assert seen[0].url.params["coed"] == "1962-02-15"
    assert payload.meta["mode"] == "csv"
    assert len(payload.values) == 12
    first = payload.values[0]
    assert first.value == Decimal("4.06")
    assert first.as_of == date(1962, 1, 2)
    assert first.source == "fred" and first.series == "DGS10"
    assert first.retrieved_at == NOW
    assert first.vintage is None and first.flags == frozenset()
    missing = [o for o in payload.values if o.value is None]
    assert len(missing) == 1
    assert missing[0].as_of == date(1962, 2, 12)
    assert missing[0].flags == frozenset({"missing"})


def test_csv_is_archived_when_archive_given(tmp_path: Path) -> None:
    body = _fixture("csv_dgs10_ok.csv")
    provider = _provider(
        lambda r: httpx.Response(200, content=body),
        archive=RawArchive(tmp_path),
    )
    payload = unwrap(provider.fetch({"series_id": "DGS10"}))
    assert payload.raw_ref is not None
    assert RawArchive(tmp_path).load(payload.raw_ref, _sha(body)) == body


def _sha(body: bytes) -> str:
    import hashlib

    return hashlib.sha256(body).hexdigest()


def test_csv_not_found_maps_to_not_found() -> None:
    provider = _provider(lambda r: httpx.Response(404, text="not found"))
    assert unwrap_err(provider.fetch({"series_id": "NOPE"})).kind is (
        ErrorKind.NOT_FOUND
    )


def test_csv_rate_limited_is_retryable_and_retried() -> None:
    responses = iter(
        [
            httpx.Response(429),
            httpx.Response(200, content=_fixture("csv_dgs10_ok.csv")),
        ]
    )
    provider = _provider(lambda r: next(responses))
    result = call_with_retry(
        lambda: provider.fetch({"series_id": "DGS10"}),
        sleep=lambda _: None,
        rng=random.Random(3),
    )
    assert is_ok(result)


def test_csv_rate_limit_status_alone_is_rate_limited() -> None:
    provider = _provider(lambda r: httpx.Response(429))
    error = unwrap_err(provider.fetch({"series_id": "DGS10"}))
    assert error.kind is ErrorKind.RATE_LIMITED and error.retryable


@pytest.mark.parametrize(
    "fixture",
    ["csv_bad_value.csv", "csv_bad_header.csv"],
)
def test_csv_bad_data_maps_to_bad_data(fixture: str) -> None:
    provider = _provider(lambda r: httpx.Response(200, content=_fixture(fixture)))
    error = unwrap_err(provider.fetch({"series_id": "DGS10"}))
    assert error.kind is ErrorKind.BAD_DATA


def test_csv_empty_body_is_bad_data() -> None:
    provider = _provider(lambda r: httpx.Response(200, content=b""))
    assert unwrap_err(provider.fetch({"series_id": "DGS10"})).kind is (
        ErrorKind.BAD_DATA
    )


def test_csv_server_error_is_unavailable() -> None:
    provider = _provider(lambda r: httpx.Response(503))
    assert unwrap_err(provider.fetch({"series_id": "DGS10"})).kind is (
        ErrorKind.UNAVAILABLE
    )


def test_transport_failure_is_unavailable_without_raising() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    provider = _provider(boom)
    assert unwrap_err(provider.fetch({"series_id": "DGS10"})).kind is (
        ErrorKind.UNAVAILABLE
    )


def test_vintage_without_key_is_unavailable_and_makes_no_call() -> None:
    provider = _provider(_no_network)
    error = unwrap_err(
        provider.fetch({"series_id": "CPIAUCSL", "vintage": "2026-11-05"})
    )
    assert error.kind is ErrorKind.UNAVAILABLE


def test_invalid_request_is_bad_data_without_call() -> None:
    provider = _provider(_no_network)
    assert unwrap_err(provider.fetch({"series_id": "../x"})).kind is (
        ErrorKind.BAD_DATA
    )
    assert unwrap_err(
        provider.fetch({"series_id": "DGS10", "start": "2026/01/01"})
    ).kind is (ErrorKind.BAD_DATA)


# ------------------------------------------------------------ API and ALFRED


def test_api_success_sends_key_and_parses_missing_dot() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=_fixture("api_observations_ok.json"))

    provider = _provider(handler, api_key=KEY)
    payload = unwrap(provider.fetch({"series_id": "DGS10", "start": "2026-12-01"}))
    assert seen[0].url.host == "api.stlouisfed.org"
    assert seen[0].url.params["api_key"] == KEY
    assert seen[0].url.params["file_type"] == "json"
    assert "realtime_start" not in seen[0].url.params
    assert payload.meta["mode"] == "api"
    values = [(o.as_of, o.value) for o in payload.values]
    assert values == [
        (date(2026, 12, 1), Decimal("4.05")),
        (date(2026, 12, 2), None),
        (date(2026, 12, 3), Decimal("4.07")),
    ]
    assert payload.values[1].flags == frozenset({"missing"})
    assert all(o.vintage is None for o in payload.values)


def test_api_vintage_sets_realtime_params_and_vintage_on_observation() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=_fixture("api_vintage_ok.json"))

    provider = _provider(handler, api_key=KEY)
    payload = unwrap(provider.fetch({"series_id": "CPIAUCSL", "vintage": "2026-11-05"}))
    assert seen[0].url.params["realtime_start"] == "2026-11-05"
    assert seen[0].url.params["realtime_end"] == "2026-11-05"
    (obs,) = payload.values
    assert obs.vintage == date(2026, 11, 5)
    assert obs.value == Decimal("3.88")


def test_api_unknown_series_maps_to_not_found() -> None:
    provider = _provider(
        lambda r: httpx.Response(
            400, content=_fixture("api_error_series_not_found.json")
        ),
        api_key=KEY,
    )
    assert unwrap_err(provider.fetch({"series_id": "NOPE"})).kind is (
        ErrorKind.NOT_FOUND
    )


def test_api_rejected_key_maps_to_terms_and_does_not_echo_message() -> None:
    provider = _provider(
        lambda r: httpx.Response(400, content=_fixture("api_error_bad_key.json")),
        api_key=KEY,
    )
    error = unwrap_err(provider.fetch({"series_id": "DGS10"}))
    assert error.kind is ErrorKind.TERMS
    assert KEY not in str(error)


def test_api_rate_limited_is_retryable() -> None:
    provider = _provider(lambda r: httpx.Response(429), api_key=KEY)
    error = unwrap_err(provider.fetch({"series_id": "DGS10"}))
    assert error.kind is ErrorKind.RATE_LIMITED and error.retryable


def test_api_bad_json_is_bad_data() -> None:
    provider = _provider(
        lambda r: httpx.Response(200, content=b'{"unexpected": true}'), api_key=KEY
    )
    assert unwrap_err(provider.fetch({"series_id": "DGS10"})).kind is (
        ErrorKind.BAD_DATA
    )


def test_api_key_never_appears_in_archive_or_errors(tmp_path: Path) -> None:
    # The archive stores the response body, which must not contain the request key.
    body = _fixture("api_observations_ok.json")
    provider = _provider(
        lambda r: httpx.Response(200, content=body),
        api_key=KEY,
        archive=RawArchive(tmp_path),
    )
    payload = unwrap(provider.fetch({"series_id": "DGS10"}))
    stored = (tmp_path / payload.raw_ref).read_bytes()
    assert KEY.encode() not in stored
    assert KEY not in repr(payload)


# ------------------------------------------------------------ key loading


def test_load_api_key_prefers_env(tmp_path: Path) -> None:
    (tmp_path / "fred_api_key").write_text("from-file\n")
    assert load_api_key({"FRED_API_KEY": " from-env "}, tmp_path) == "from-env"


def test_load_api_key_reads_secrets_file(tmp_path: Path) -> None:
    (tmp_path / "fred_api_key").write_text("from-file\n")
    env = {"PLATFORM_SECRETS_DIR": str(tmp_path)}
    assert load_api_key(env) == "from-file"


def test_load_api_key_absent_returns_none(tmp_path: Path) -> None:
    assert load_api_key({}) is None
    assert load_api_key({"PLATFORM_SECRETS_DIR": str(tmp_path)}) is None
    (tmp_path / "fred_api_key").write_text("   \n")
    assert load_api_key({"PLATFORM_SECRETS_DIR": str(tmp_path)}) is None


def test_load_api_key_uses_process_env_by_default(monkeypatch) -> None:
    monkeypatch.setenv("FRED_API_KEY", "process-env-key")
    assert load_api_key() == "process-env-key"
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    monkeypatch.delenv("PLATFORM_SECRETS_DIR", raising=False)
    assert load_api_key() is None


def test_provider_without_key_uses_csv_mode() -> None:
    assert _provider(_no_network).mode == "csv"
    assert _provider(_no_network, api_key=KEY).mode == "api"


# ------------------------------------------------------------ live (skipped in CI)


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live network test; set PLATFORM_LIVE_TESTS=1 to run",
)
def test_live_keyless_csv_returns_recent_dgs10() -> None:
    provider = FredProvider()
    result = provider.fetch({"series_id": "DGS10", "start": "2026-11-01"})
    assert is_ok(result)
    payload = unwrap(result)
    assert payload.values and all(o.source == "fred" for o in payload.values)
    assert fred.RATE_LIMIT.per_second == 1.0


# ------------------------------------------------ domain SeriesSource (D30)


def test_domain_observations_return_ascending_sequence_on_csv() -> None:
    provider = _provider(
        lambda request: httpx.Response(200, content=_fixture("csv_dgs10_ok.csv"))
    )
    rows = unwrap(provider.observations("DGS10", date(1962, 1, 1), date(1962, 3, 1)))
    assert [o.as_of for o in rows] == sorted(o.as_of for o in rows)
    assert rows[0].as_of == date(1962, 1, 2) and rows[0].value == Decimal("4.06")


def test_domain_meta_returns_newest_observation() -> None:
    provider = _provider(
        lambda request: httpx.Response(200, content=_fixture("csv_dgs10_ok.csv"))
    )
    (latest,) = unwrap(provider.meta("DGS10"))
    assert latest.as_of == date(1962, 2, 15) and latest.value == Decimal("4.02")


def test_domain_vintage_without_key_is_err_unavailable() -> None:
    result = _provider(_no_network).observations(
        "DGS10", date(1962, 1, 1), date(1962, 3, 1), vintage=date(1962, 2, 1)
    )
    assert unwrap_err(result).kind is ErrorKind.UNAVAILABLE


# ------------------------------------------------------------ VolIndexSource (D39)
# Fixtures csv_vixcls_ok.csv and csv_vxvcls_ok.csv are hand-built in the FRED CSV
# format, with the 2026-12-03 closes (VIXCLS 18.46, VXVCLS 20.31) checked on
# fred.stlouisfed.org on 2026-12-07. The other rows are illustrative, not recorded.


def _vol(handler) -> fred.FredVolIndexSource:
    return fred.FredVolIndexSource(_provider(handler))


def test_vol_index_vix_maps_to_vixcls_with_fred_provenance() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=_fixture("csv_vixcls_ok.csv"))

    values = unwrap(_vol(handler).daily("VIX"))
    assert seen[0].url.params["id"] == "VIXCLS"
    assert [o.as_of for o in values] == [
        date(2026, 12, 1),
        date(2026, 12, 2),
        date(2026, 12, 3),
    ]
    assert values[-1].value == Decimal("18.46")
    assert values[-1].source == "fred" and values[-1].series == "VIXCLS"
    assert values[-1].retrieved_at == NOW
    assert values[1].value is None and "missing" in values[1].flags


def test_vol_index_vix3m_maps_to_vxvcls() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=_fixture("csv_vxvcls_ok.csv"))

    values = unwrap(_vol(handler).daily("VIX3M"))
    assert seen[0].url.params["id"] == "VXVCLS"
    assert values[-1].value == Decimal("20.31") and values[-1].series == "VXVCLS"


@pytest.mark.parametrize("index", ["VIX9D", "VIX6M", "SKEW"])
def test_vol_index_not_on_fred_is_explicit_not_found_without_call(index: str) -> None:
    source = _vol(_no_network)
    error = unwrap_err(source.daily(index))
    assert error.kind is ErrorKind.NOT_FOUND
    assert not error.retryable
    assert index in error.message


def test_vol_index_unknown_id_is_not_found_without_call() -> None:
    error = unwrap_err(_vol(_no_network).daily("VIX99"))
    assert error.kind is ErrorKind.NOT_FOUND


def test_vol_index_upstream_failure_is_passed_through() -> None:
    source = _vol(lambda r: httpx.Response(500, content=b""))
    error = unwrap_err(source.daily("VIX"))
    assert error.kind is ErrorKind.UNAVAILABLE and error.retryable


@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live network test; set PLATFORM_LIVE_TESTS=1 to run",
)
def test_live_vol_index_vix_returns_recent_closes() -> None:
    source = fred.FredVolIndexSource(FredProvider())
    values = unwrap(source.daily("VIX"))
    assert values and values[-1].series == "VIXCLS" and values[-1].source == "fred"
