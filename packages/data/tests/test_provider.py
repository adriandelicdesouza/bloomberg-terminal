"""Tests for the provider protocol slice (issue #73). No network: MockTransport only."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from platform_data.archive import ArchiveIntegrityError, GzipCodec, RawArchive
from platform_data.provider import (
    RETRYABLE_KINDS,
    ErrorKind,
    Observation,
    Payload,
    Provider,
    ProviderError,
    RateLimit,
    Request,
)
from platform_data.ratelimit import RateLimiter
from platform_data.retry import RetryPolicy, call_with_retry

# ---------------------------------------------------------------- rate limiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def test_rate_limit_rejects_non_positive() -> None:
    with pytest.raises(ValueError):
        RateLimit(per_second=0)


def test_rate_limiter_first_call_does_not_wait() -> None:
    fake = FakeClock()
    limiter = RateLimiter(RateLimit(per_second=2), clock=fake.clock, sleep=fake.sleep)
    assert limiter.acquire() == 0.0
    assert fake.slept == []


def test_rate_limiter_spaces_calls_by_interval() -> None:
    fake = FakeClock()
    limiter = RateLimiter(RateLimit(per_second=4), clock=fake.clock, sleep=fake.sleep)
    assert limiter.interval == 0.25
    limiter.acquire()
    assert limiter.acquire() == pytest.approx(0.25)
    assert limiter.acquire() == pytest.approx(0.25)
    assert fake.slept == [pytest.approx(0.25), pytest.approx(0.25)]


def test_rate_limiter_no_wait_after_idle_time() -> None:
    fake = FakeClock()
    limiter = RateLimiter(RateLimit(per_second=1), clock=fake.clock, sleep=fake.sleep)
    limiter.acquire()
    fake.now += 10.0
    assert limiter.acquire() == 0.0


# ---------------------------------------------------------------- retry


def _failing(kinds: list[ErrorKind], result: str = "ok"):
    """Operation that raises each kind in order, then returns ``result``."""
    queue = list(kinds)
    calls = {"n": 0}

    def operation() -> str:
        calls["n"] += 1
        if queue:
            raise ProviderError("fred", queue.pop(0), "boom")
        return result

    return operation, calls


def test_retryable_kinds_are_transient_only() -> None:
    assert RETRYABLE_KINDS == {ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED}
    assert ProviderError("fred", ErrorKind.TERMS, "x").retryable is False
    assert ProviderError("fred", ErrorKind.NOT_FOUND, "x").retryable is False
    assert ProviderError("fred", ErrorKind.BAD_DATA, "x").retryable is False


def test_retry_policy_rejects_bad_values() -> None:
    with pytest.raises(ValueError):
        RetryPolicy(attempts=0)
    with pytest.raises(ValueError):
        RetryPolicy(base_delay=-1)
    with pytest.raises(ValueError):
        RetryPolicy(max_delay=-1)


def test_retry_delay_is_capped_full_jitter() -> None:
    policy = RetryPolicy(attempts=5, base_delay=1.0, max_delay=3.0)
    rng = random.Random(0)
    for retry_number, ceiling in [(1, 1.0), (2, 2.0), (3, 3.0), (6, 3.0)]:
        for _ in range(50):
            assert 0.0 <= policy.delay(retry_number, rng) <= ceiling


def test_retry_succeeds_after_transient_errors() -> None:
    operation, calls = _failing([ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED])
    slept: list[float] = []
    result = call_with_retry(
        operation,
        RetryPolicy(attempts=3, base_delay=1.0, max_delay=10.0),
        sleep=slept.append,
        rng=random.Random(1),
    )
    assert result == "ok"
    assert calls["n"] == 3
    assert len(slept) == 2
    assert slept[0] <= 1.0 and slept[1] <= 2.0


def test_retry_gives_up_after_attempts_and_reraises_last_error() -> None:
    operation, calls = _failing([ErrorKind.UNAVAILABLE] * 5)
    with pytest.raises(ProviderError) as info:
        call_with_retry(operation, RetryPolicy(attempts=3), sleep=lambda _: None)
    assert info.value.kind is ErrorKind.UNAVAILABLE
    assert calls["n"] == 3


@pytest.mark.parametrize(
    "kind", [ErrorKind.TERMS, ErrorKind.NOT_FOUND, ErrorKind.BAD_DATA]
)
def test_non_retryable_errors_fail_on_first_attempt(kind: ErrorKind) -> None:
    operation, calls = _failing([kind])
    slept: list[float] = []
    with pytest.raises(ProviderError) as info:
        call_with_retry(operation, RetryPolicy(attempts=3), sleep=slept.append)
    assert info.value.kind is kind
    assert calls["n"] == 1
    assert slept == []


def test_retry_passes_through_success_without_sleeping() -> None:
    operation, calls = _failing([])
    slept: list[float] = []
    assert call_with_retry(operation, sleep=slept.append) == "ok"
    assert calls["n"] == 1
    assert slept == []


def test_retry_does_not_catch_unrelated_exceptions() -> None:
    def operation() -> str:
        raise KeyError("not a provider error")

    with pytest.raises(KeyError):
        call_with_retry(operation, sleep=lambda _: None)


# ---------------------------------------------------------------- archive


def test_archive_round_trip_and_layout(tmp_path) -> None:
    archive = RawArchive(tmp_path)
    stored = archive.store("fred", b"DATE,VALUE\n2026-01-02,4.1\n")
    assert stored.already_present is False
    assert stored.relative_path.startswith("fred/")
    assert stored.relative_path.endswith(f"/{stored.sha256}.gz")
    assert (tmp_path / stored.relative_path).exists()
    assert (
        archive.load(stored.relative_path, stored.sha256)
        == b"DATE,VALUE\n2026-01-02,4.1\n"
    )


def test_archive_store_is_content_addressed_and_idempotent(tmp_path) -> None:
    archive = RawArchive(tmp_path)
    first = archive.store("fred", b"same")
    second = archive.store("fred", b"same")
    assert second.already_present is True
    assert second.relative_path == first.relative_path
    assert second.stored_size == first.stored_size


def test_archive_files_are_read_only(tmp_path) -> None:
    archive = RawArchive(tmp_path)
    stored = archive.store("fred", b"x")
    assert (tmp_path / stored.relative_path).stat().st_mode & 0o222 == 0


def test_archive_gzip_output_is_deterministic(tmp_path) -> None:
    codec = GzipCodec()
    assert codec.compress(b"abc") == codec.compress(b"abc")


def test_archive_detects_corruption(tmp_path) -> None:
    archive = RawArchive(tmp_path)
    stored = archive.store("fred", b"original")
    with pytest.raises(ArchiveIntegrityError):
        archive.load(stored.relative_path, "0" * 64)


def test_archive_rejects_invalid_provider_code(tmp_path) -> None:
    with pytest.raises(ValueError):
        RawArchive(tmp_path).store("../evil", b"x")


def test_archive_codec_is_pluggable(tmp_path) -> None:
    class Reverse:
        suffix = "rev"

        def compress(self, data: bytes) -> bytes:
            return data[::-1]

        def decompress(self, data: bytes) -> bytes:
            return data[::-1]

    archive = RawArchive(tmp_path, codec=Reverse())
    stored = archive.store("fred", b"abc")
    assert stored.relative_path.endswith(".rev")
    assert (tmp_path / stored.relative_path).read_bytes() == b"cba"
    assert archive.load(stored.relative_path, stored.sha256) == b"abc"


# ------------------------------------------------------- protocol with MockTransport


class MockFredPrice:
    """Test-only adapter: fetches one CSV line through httpx and returns a Payload."""

    id = "fred"
    terms_checked = date(2026, 12, 6)
    rate_limit = RateLimit(per_second=2)

    def __init__(self, transport: httpx.BaseTransport) -> None:
        self._client = httpx.Client(transport=transport)

    def fetch(self, request: Request) -> Payload:
        try:
            response = self._client.get(
                "https://example.invalid/series", params=dict(request)
            )
        except httpx.TransportError as exc:
            raise ProviderError(
                self.id, ErrorKind.UNAVAILABLE, type(exc).__name__
            ) from exc
        if response.status_code == 429:
            raise ProviderError(self.id, ErrorKind.RATE_LIMITED, "HTTP 429")
        if response.status_code == 404:
            raise ProviderError(self.id, ErrorKind.NOT_FOUND, "unknown series")
        if response.status_code != 200:
            raise ProviderError(
                self.id, ErrorKind.UNAVAILABLE, f"HTTP {response.status_code}"
            )
        retrieved = datetime(2026, 12, 6, tzinfo=UTC)
        try:
            value = Decimal(response.text.strip())
        except ArithmeticError as exc:
            raise ProviderError(self.id, ErrorKind.BAD_DATA, "not a number") from exc
        obs = Observation(
            source=self.id,
            series=request["series_id"],
            as_of=date(2026, 12, 5),
            value=value,
            retrieved_at=retrieved,
        )
        return Payload(values=(obs,))


def test_adapter_satisfies_provider_protocol() -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(200, text="4.10"))
    adapter = MockFredPrice(transport)
    assert isinstance(adapter, Provider)


def test_adapter_fetch_through_mock_transport_with_retry() -> None:
    responses = iter(
        [httpx.Response(503), httpx.Response(429), httpx.Response(200, text="4.10")]
    )
    adapter = MockFredPrice(httpx.MockTransport(lambda r: next(responses)))
    payload = call_with_retry(
        lambda: adapter.fetch({"series_id": "DGS10"}),
        sleep=lambda _: None,
        rng=random.Random(2),
    )
    (obs,) = payload.values
    assert obs.value == Decimal("4.10")
    assert obs.source == "fred"
    assert obs.retrieved_at.tzinfo is not None


def test_adapter_maps_http_errors_to_kinds() -> None:
    cases = {
        404: ErrorKind.NOT_FOUND,
        429: ErrorKind.RATE_LIMITED,
        500: ErrorKind.UNAVAILABLE,
    }
    for status, kind in cases.items():
        adapter = MockFredPrice(
            httpx.MockTransport(lambda r, s=status: httpx.Response(s))
        )
        with pytest.raises(ProviderError) as info:
            adapter.fetch({"series_id": "X"})
        assert info.value.kind is kind


def test_adapter_maps_transport_failure_to_unavailable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    adapter = MockFredPrice(httpx.MockTransport(boom))
    with pytest.raises(ProviderError) as info:
        adapter.fetch({"series_id": "X"})
    assert info.value.kind is ErrorKind.UNAVAILABLE


def test_adapter_maps_unparseable_body_to_bad_data() -> None:
    adapter = MockFredPrice(
        httpx.MockTransport(lambda r: httpx.Response(200, text="n/a x"))
    )
    with pytest.raises(ProviderError) as info:
        adapter.fetch({"series_id": "X"})
    assert info.value.kind is ErrorKind.BAD_DATA
