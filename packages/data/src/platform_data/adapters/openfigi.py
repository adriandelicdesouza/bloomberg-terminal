"""OpenFIGI identifier mapping adapter (spec 05 ``IdentifierSource``, D7c, issue #94).

Source: OpenFIGI API v3, ``POST https://api.openfigi.com/v3/mapping``.

Terms and limits, verified against the official pages on ``TERMS_CHECKED``:

- ``TERMS_URLS``: https://www.openfigi.com/api/documentation and
  https://www.openfigi.com/docs/terms-of-service
- Terms: the API is free and open to the public. Section 1 of the terms permits use
  of FIGI identifiers for any purpose, commercial or non-commercial. No attribution
  requirement. Use of the FIGI and OPENFIGI marks must not imply Bloomberg endorsement.
- Mapping limits per 60-second window, per API key or per IP without a key:
  without a key 25 requests and 10 jobs per request; with a free key
  (header ``X-OPENFIGI-APIKEY``) 250 requests and 100 jobs per request.
- HTTP 429 means rate limited; the ``retry-after`` header gives seconds to wait.

The API key is optional. It is read from the ``OPENFIGI_API_KEY`` environment variable,
or from a file named by the caller. It is never written to code, logs or fixtures.
Without a key the adapter runs in keyless mode with the lower limits.

Failures are returned as ``Err(ProviderError)``. A per-identifier ``warning`` or
``error`` from OpenFIGI is not a request failure: it becomes an unmapped
:class:`FigiMapping` with a data-quality flag.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from platform_data.provider import (
    ErrorKind,
    Observation,
    Payload,
    ProviderError,
    RateLimit,
    Request,
)
from platform_data.ratelimit import RateLimiter
from platform_data.result import Err, Ok, Result
from platform_data.retry import RetryPolicy, call_with_retry

PROVIDER_ID = "openfigi"
TERMS_CHECKED = date(2026, 12, 6)
TERMS_URLS = (
    "https://www.openfigi.com/api/documentation",
    "https://www.openfigi.com/docs/terms-of-service",
)
BASE_URL = "https://api.openfigi.com"
MAPPING_PATH = "/v3/mapping"
API_KEY_HEADER = "X-OPENFIGI-APIKEY"
API_KEY_ENV = "OPENFIGI_API_KEY"
USER_AGENT = "platform-data/0.0.0 (identifier mapping)"

# Limits from TERMS_URLS: requests per minute and jobs per request.
KEYLESS_REQUESTS_PER_MINUTE = 25
KEYLESS_JOBS_PER_REQUEST = 10
KEYED_REQUESTS_PER_MINUTE = 250
KEYED_JOBS_PER_REQUEST = 100

FLAG_NOT_FOUND = "figi_not_found"
FLAG_JOB_ERROR = "figi_job_error"
FLAG_AMBIGUOUS = "figi_ambiguous"


@dataclass(frozen=True, slots=True)
class FigiMatch:
    """One instrument returned by OpenFIGI for a mapping job."""

    figi: str
    name: str | None
    ticker: str | None
    exch_code: str | None
    composite_figi: str | None
    share_class_figi: str | None
    security_type: str | None
    market_sector: str | None


@dataclass(frozen=True, slots=True)
class FigiMapping:
    """Provenance-carrying result for one requested identifier.

    ``matches`` is empty when OpenFIGI found nothing or returned a per-job error;
    ``flags`` says which. ``as_of`` is the retrieval date, because the mapping has no
    value date. ``retrieved_at`` is the UTC time of the request.
    """

    source: str
    id_type: str
    id_value: str
    as_of: date
    retrieved_at: datetime
    matches: tuple[FigiMatch, ...] = ()
    flags: frozenset[str] = field(default_factory=frozenset)

    @property
    def figi(self) -> str | None:
        """The first match's FIGI, or ``None`` when unmapped."""
        return self.matches[0].figi if self.matches else None


def load_api_key(
    environ: Mapping[str, str] | None = None, secrets_file: Path | None = None
) -> str | None:
    """Return the API key from the environment, else from ``secrets_file``.

    Returns ``None`` for keyless mode. The file holds only the key, one line; it is
    never logged or stored in the module.
    """
    env = os.environ if environ is None else environ
    value = env.get(API_KEY_ENV, "").strip()
    if value:
        return value
    if secrets_file is not None and secrets_file.is_file():
        text = secrets_file.read_text(encoding="utf-8").strip()
        return text or None
    return None


class OpenFigiSource:
    """``IdentifierSource`` for OpenFIGI. Keyless by default, keyed if a key is set."""

    id = PROVIDER_ID
    terms_checked = TERMS_CHECKED

    def __init__(
        self,
        api_key: str | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        base_url: str = BASE_URL,
        clock: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
        retry_policy: RetryPolicy | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._api_key = api_key or None
        self.jobs_per_request = (
            KEYED_JOBS_PER_REQUEST if self._api_key else KEYLESS_JOBS_PER_REQUEST
        )
        per_minute = (
            KEYED_REQUESTS_PER_MINUTE if self._api_key else KEYLESS_REQUESTS_PER_MINUTE
        )
        self.rate_limit = RateLimit(per_second=per_minute / 60.0)
        self.mode = "keyed" if self._api_key else "keyless"
        limiter_kwargs: dict[str, Any] = {}
        if clock is not None:
            limiter_kwargs["clock"] = clock
        if sleep is not None:
            limiter_kwargs["sleep"] = sleep
        self._limiter = RateLimiter(self.rate_limit, **limiter_kwargs)
        self._sleep = sleep
        self._retry_policy = retry_policy or RetryPolicy()
        self._now = now
        headers = {"User-Agent": USER_AGENT, "Content-Type": "application/json"}
        if self._api_key:
            headers[API_KEY_HEADER] = self._api_key
        self._client = httpx.Client(
            base_url=base_url, headers=headers, transport=transport, timeout=20.0
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> OpenFigiSource:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        """``Provider`` view: map one identifier given as ``idType`` and ``idValue``.

        One :class:`Observation` per request, with ``value`` set to ``None`` because a
        mapping has no number. The FIGI and identity fields go in ``meta``. An unmapped
        identifier returns ``Ok`` with a not-found flag and no ``figi`` in ``meta``.
        """
        id_value = request.get("idValue")
        if not id_value:
            return Err(_err(ErrorKind.BAD_DATA, "request needs idValue"))
        id_type = request.get("idType", "TICKER")
        result = self.map([(id_type, id_value)], exch_code=request.get("exchCode"))
        if isinstance(result, Err):
            return result
        (mapping,) = result.value
        observation = Observation(
            source=PROVIDER_ID,
            series=f"{id_type}:{id_value}",
            as_of=mapping.as_of,
            value=None,
            retrieved_at=mapping.retrieved_at,
            flags=mapping.flags,
        )
        meta: dict[str, str] = {}
        if mapping.matches:
            first = mapping.matches[0]
            meta["figi"] = first.figi
            if first.name:
                meta["name"] = first.name
            if first.composite_figi:
                meta["composite_figi"] = first.composite_figi
            if first.share_class_figi:
                meta["share_class_figi"] = first.share_class_figi
        return Ok(Payload(values=(observation,), meta=meta))

    def map(
        self,
        identifiers: Sequence[tuple[str, str]] | Sequence[str],
        *,
        exch_code: str | None = None,
    ) -> Result[tuple[FigiMapping, ...], ProviderError]:
        """Map identifiers to FIGIs.

        ``identifiers`` are ``(idType, idValue)`` pairs, for example
        ``("TICKER", "IBM")``, or plain strings, which are treated as ``TICKER``.
        Batches are split to the mode's jobs-per-request limit. Returns one
        :class:`FigiMapping` per input, in input order, or the first request ``Err``.
        """
        pairs: list[tuple[str, str]] = []
        for item in identifiers:
            if isinstance(item, tuple):
                pairs.append((item[0], item[1]))
            else:
                pairs.append(("TICKER", item))
        out: list[FigiMapping] = []
        for start in range(0, len(pairs), self.jobs_per_request):
            chunk = pairs[start : start + self.jobs_per_request]
            result = self._map_chunk(chunk, exch_code)
            if isinstance(result, Err):
                return result
            out.extend(result.value)
        return Ok(tuple(out))

    def _map_chunk(
        self, chunk: list[tuple[str, str]], exch_code: str | None
    ) -> Result[tuple[FigiMapping, ...], ProviderError]:
        body = []
        for id_type, id_value in chunk:
            job: dict[str, str] = {"idType": id_type, "idValue": id_value}
            if exch_code:
                job["exchCode"] = exch_code
            body.append(job)

        def attempt() -> Result[list[Any], ProviderError]:
            return self._post(body)

        kwargs: dict[str, Any] = {"policy": self._retry_policy}
        if self._sleep is not None:
            kwargs["sleep"] = self._sleep
        result = call_with_retry(attempt, **kwargs)
        if isinstance(result, Err):
            return result
        retrieved_at = self._now()
        as_of = retrieved_at.date()
        mappings: list[FigiMapping] = []
        for (id_type, id_value), entry in zip(chunk, result.value, strict=True):
            mappings.append(_to_mapping(id_type, id_value, entry, as_of, retrieved_at))
        return Ok(tuple(mappings))

    def _post(self, body: list[dict[str, str]]) -> Result[list[Any], ProviderError]:
        """One HTTP request. Maps transport, status and parse failures to ``Err``."""
        self._limiter.acquire()
        try:
            response = self._client.post(MAPPING_PATH, json=body)
        except httpx.HTTPError as exc:
            return Err(
                _err(ErrorKind.UNAVAILABLE, f"network error: {exc.__class__.__name__}")
            )
        status = response.status_code
        if status == 429:
            return Err(_err(ErrorKind.RATE_LIMITED, "HTTP 429 from OpenFIGI"))
        if status in (401, 403):
            return Err(_err(ErrorKind.TERMS, f"HTTP {status}: access refused"))
        if status >= 500:
            return Err(_err(ErrorKind.UNAVAILABLE, f"HTTP {status}"))
        if status != 200:
            return Err(_err(ErrorKind.BAD_DATA, f"unexpected HTTP {status}"))
        try:
            payload = response.json()
        except ValueError:
            return Err(_err(ErrorKind.BAD_DATA, "response is not JSON"))
        if not isinstance(payload, list) or len(payload) != len(body):
            return Err(
                _err(ErrorKind.BAD_DATA, "response length does not match request")
            )
        for entry in payload:
            if not isinstance(entry, dict):
                return Err(_err(ErrorKind.BAD_DATA, "response entry is not an object"))
        return Ok(payload)


def _err(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


def _to_mapping(
    id_type: str,
    id_value: str,
    entry: dict[str, Any],
    as_of: date,
    retrieved_at: datetime,
) -> FigiMapping:
    base: dict[str, Any] = {
        "source": PROVIDER_ID,
        "id_type": id_type,
        "id_value": id_value,
        "as_of": as_of,
        "retrieved_at": retrieved_at,
    }
    data = entry.get("data")
    if isinstance(data, list) and data:
        matches = tuple(
            _match(item) for item in data if isinstance(item, dict) and item.get("figi")
        )
        if matches:
            flags = frozenset({FLAG_AMBIGUOUS}) if len(matches) > 1 else frozenset()
            return FigiMapping(matches=matches, flags=flags, **base)
    if "warning" in entry:
        return FigiMapping(flags=frozenset({FLAG_NOT_FOUND}), **base)
    if "error" in entry:
        return FigiMapping(flags=frozenset({FLAG_JOB_ERROR}), **base)
    return FigiMapping(flags=frozenset({FLAG_NOT_FOUND}), **base)


def _match(item: dict[str, Any]) -> FigiMatch:
    def text(key: str) -> str | None:
        value = item.get(key)
        return value if isinstance(value, str) and value else None

    return FigiMatch(
        figi=str(item["figi"]),
        name=text("name"),
        ticker=text("ticker"),
        exch_code=text("exchCode"),
        composite_figi=text("compositeFIGI"),
        share_class_figi=text("shareClassFIGI"),
        security_type=text("securityType"),
        market_sector=text("marketSector"),
    )
