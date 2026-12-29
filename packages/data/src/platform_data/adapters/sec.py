"""SEC EDGAR adapter: submissions, companyfacts and frames (issue #83; D7, D7a, D7c).

Port of ERP m2-ingestion ``ingestion/{sec,sec_parse}.py``. Terms and endpoints verified
2026-12-06 (``TERMS_CHECKED``):

- https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data:
  "Current max request rate: 10 requests/second"; declare a User-Agent with contact
  details; no unclassified bots; "download only what you need".
- https://www.sec.gov/search-filings/edgar-application-programming-interfaces: no API
  key. Endpoints: ``data.sec.gov/submissions/CIK##########.json``,
  ``data.sec.gov/api/xbrl/companyfacts/CIK##########.json``,
  ``data.sec.gov/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{period}.json``
  (period ``CY####``, ``CY####Q#`` or ``CY####Q#I``).
- https://www.sec.gov/privacy: sec.gov information "is considered public information
  and may be copied or further distributed"; cite the SEC as the source.

Rate limit used: 5 requests per second, one limiter shared by every SEC client in the
process (ERP D45). User-Agent: the owner's contact string from env ``SEC_USER_AGENT``
or ``${PLATFORM_SECRETS_DIR}/sec_user_agent``. There is no default: without a valid
value no request is sent (``Err(TERMS)``). It is never logged or stored.

Values are Decimal. Every fact keeps its accession number and tag. Non-US filers
(business address and incorporation outside the US) carry the ``non_us_filer`` flag.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

import httpx

from platform_data.archive import RawArchive
from platform_data.provider import (
    ErrorKind,
    Observation,
    Payload,
    ProviderError,
    RateLimit,
    Request,
    values_of,
)
from platform_data.ratelimit import RateLimiter
from platform_data.result import Err, Ok, Result
from platform_data.retry import call_with_retry

PROVIDER_ID: Final = "sec_edgar"
TERMS_CHECKED: Final = date(2026, 12, 6)
TERMS_URLS: Final = (
    "https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data",
    "https://www.sec.gov/search-filings/edgar-application-programming-interfaces",
    "https://www.sec.gov/privacy",
)
DATA_BASE: Final = "https://data.sec.gov"
ARCHIVE_BASE: Final = "https://www.sec.gov/Archives/edgar/data"
RATE_LIMIT: Final = RateLimit(per_second=5.0)
UA_ENV: Final = "SEC_USER_AGENT"
UA_FILE: Final = "sec_user_agent"
SECRETS_DIR_ENV: Final = "PLATFORM_SECRETS_DIR"
_TIMEOUT: Final = httpx.Timeout(30.0)

# One limiter per process: every SEC client shares it (ERP D45).
_PROCESS_LIMITER = RateLimiter(RATE_LIMIT)

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
_RESERVED = re.compile(
    r"@(?:[\w-]+\.)*(example\.(com|org|net)|[\w-]+\.(test|invalid|example|localhost))\b",
    re.IGNORECASE,
)
_PLACEHOLDER = re.compile(
    r"placeholder|changeme|your[-_ .]?(name|email)|todo|xxx", re.I
)
_CIK = re.compile(r"^\d{1,10}$")
_TAG = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,200}$")
_TAXONOMY = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
_UNIT = re.compile(r"^[A-Za-z0-9-]{1,40}$")
_PERIOD = re.compile(r"^CY\d{4}(Q[1-4]I?)?$")
_ACCESSION = re.compile(r"^\d{10}-\d{2}-\d{6}$")
_DOCUMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")

US_CODES: Final = frozenset(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT "
    "NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR".split()
)
CANADIAN_CODES: Final = frozenset("A0 A1 A2 A3 A4 A5 A6 A7 A8 A9 B0 Z4".split())


def _error(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


def _raise_for_status(status: int) -> None:
    if status == 200:
        return
    if status == 429:
        raise _error(ErrorKind.RATE_LIMITED, "HTTP 429")
    if status >= 500:
        raise _error(ErrorKind.UNAVAILABLE, f"HTTP {status}")
    if status == 404:
        raise _error(ErrorKind.NOT_FOUND, "HTTP 404")
    if status == 403:
        # SEC answers 403 to undeclared or blocked clients.
        raise _error(ErrorKind.TERMS, "HTTP 403 (User-Agent refused or rate exceeded)")
    raise _error(ErrorKind.BAD_DATA, f"HTTP {status}")


def validate_user_agent(value: str | None) -> str:
    """The owner's contact string, or ProviderError(TERMS). Never echoes the value."""
    if value is None or not value.strip():
        raise _error(ErrorKind.TERMS, f"SEC User-Agent not configured (set {UA_ENV})")
    text = value.strip()
    if not _EMAIL.search(text):
        raise _error(ErrorKind.TERMS, "SEC User-Agent must include a contact email")
    if _RESERVED.search(text) or _PLACEHOLDER.search(text):
        raise _error(ErrorKind.TERMS, "SEC User-Agent looks like a placeholder")
    return text


def load_user_agent(
    env: Mapping[str, str] | None = None, secrets_dir: Path | None = None
) -> str | None:
    environ = os.environ if env is None else env
    value = environ.get(UA_ENV, "").strip()
    if value:
        return value
    raw = str(secrets_dir) if secrets_dir else environ.get(SECRETS_DIR_ENV, "").strip()
    if not raw:
        return None
    try:
        return (Path(raw) / UA_FILE).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


# ------------------------------------------------------------------ parsers

COMPANY_TICKERS_URL: Final = "https://www.sec.gov/files/company_tickers.json"


def parse_company_tickers(raw: bytes) -> dict[str, str]:
    """Parse SEC's company_tickers.json, a map of rows with cik_str and ticker.

    Tickers are upper-cased. A duplicate ticker keeps its first CIK, the file's order.
    """
    doc = _json(raw)
    if not isinstance(doc, dict):
        raise _error(ErrorKind.BAD_DATA, "company_tickers: not an object")
    out: dict[str, str] = {}
    for row in doc.values():
        if not isinstance(row, dict):
            continue
        ticker = str(row.get("ticker", "")).strip().upper()
        cik = row.get("cik_str")
        # _json parses integers as Decimal; a CIK must be a positive whole number.
        if not ticker or not isinstance(cik, Decimal) or cik <= 0 or cik % 1 != 0:
            continue
        out.setdefault(ticker, str(int(cik)).zfill(10))
    return out


def _json(payload: bytes) -> Any:
    try:
        return json.loads(payload, parse_float=Decimal, parse_int=Decimal)
    except (ValueError, UnicodeDecodeError) as exc:
        raise _error(ErrorKind.BAD_DATA, f"invalid JSON: {exc}") from exc


def _date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise _error(ErrorKind.BAD_DATA, f"invalid date {value!r}") from exc


def _country(code: str | None) -> str | None:
    if not code:
        return None
    return "US" if code in US_CODES else "CA" if code in CANADIAN_CODES else "other"


@dataclass(frozen=True)
class FilingRow:
    accession: str
    form: str
    filed_date: date
    period_end: date | None
    primary_document: str | None


@dataclass(frozen=True)
class BusinessAddress:
    """The filer's ``addresses.business`` block, as the SEC gives it (no geocoding)."""

    street1: str | None
    street2: str | None
    city: str | None
    state_or_country: str | None  # SEC code, e.g. "CA" or a foreign code such as "A6"
    state_or_country_description: str | None
    zip_code: str | None


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def parse_business_address(doc: Mapping[str, Any]) -> BusinessAddress | None:
    """None when the submissions document has no business address block."""
    addresses = doc.get("addresses")
    business = addresses.get("business") if isinstance(addresses, Mapping) else None
    if not isinstance(business, Mapping) or not business:
        return None
    return BusinessAddress(
        street1=_text(business.get("street1")),
        street2=_text(business.get("street2")),
        city=_text(business.get("city")),
        state_or_country=_text(business.get("stateOrCountry")),
        state_or_country_description=_text(business.get("stateOrCountryDescription")),
        zip_code=_text(business.get("zipCode")),
    )


Profile = tuple[Sequence[Observation], "BusinessAddress | None", "str | None"]


@dataclass(frozen=True)
class Submission:
    cik: int
    name: str
    tickers: tuple[str, ...]
    exchanges: tuple[str, ...]
    sic: str | None
    fiscal_year_end_mmdd: str | None
    country: str | None  # "US", "CA", "other" or None when the filing gives no code
    filings: tuple[FilingRow, ...]
    business_address: BusinessAddress | None = None

    @property
    def non_us_filer(self) -> bool:
        return self.country not in (None, "US")


def parse_submissions(payload: bytes) -> Submission:
    doc = _json(payload)
    try:
        recent = doc["filings"]["recent"]
        n = len(recent["accessionNumber"])
        filings = tuple(
            FilingRow(
                str(recent["accessionNumber"][i]),
                str(recent["form"][i]),
                _date(recent["filingDate"][i]) or date.min,
                _date(recent["reportDate"][i]) if "reportDate" in recent else None,
                (str(recent["primaryDocument"][i]) or None)
                if "primaryDocument" in recent
                else None,
            )
            for i in range(n)
        )
        business = (doc.get("addresses") or {}).get("business") or {}
        address = parse_business_address(doc)
        fye = doc.get("fiscalYearEnd")
        return Submission(
            cik=int(doc["cik"]),
            name=str(doc["name"]),
            tickers=tuple(str(t).upper() for t in doc.get("tickers") or ()),
            exchanges=tuple(str(e) if e else "" for e in doc.get("exchanges") or ()),
            sic=str(doc["sic"]) if doc.get("sic") else None,
            fiscal_year_end_mmdd=str(fye) if fye and len(str(fye)) == 4 else None,
            country=_country(business.get("stateOrCountry"))
            or _country(doc.get("stateOfIncorporation")),
            filings=filings,
            business_address=address,
        )
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise _error(ErrorKind.BAD_DATA, f"submissions missing field: {exc}") from exc


@dataclass(frozen=True)
class RawFact:
    taxonomy: str
    tag: str
    unit: str
    value: Decimal
    period_start: date | None
    period_end: date
    fiscal_year: int | None
    fiscal_period: str | None
    form: str
    filed_date: date
    accession: str
    frame: str | None


def parse_companyfacts(payload: bytes) -> tuple[int, list[RawFact]]:
    doc = _json(payload)
    try:
        cik = int(doc["cik"])
        taxonomies = doc["facts"]
        facts: list[RawFact] = []
        for taxonomy, concepts in taxonomies.items():
            for tag, body in concepts.items():
                for unit, rows in (body.get("units") or {}).items():
                    for o in rows:
                        facts.append(_fact(str(taxonomy), str(tag), str(unit), o))
    except (KeyError, TypeError, AttributeError) as exc:
        raise _error(ErrorKind.BAD_DATA, f"companyfacts malformed: {exc}") from exc
    return cik, facts


def _fact(taxonomy: str, tag: str, unit: str, o: Mapping[str, Any]) -> RawFact:
    end, filed = _date(o.get("end")), _date(o.get("filed"))
    if end is None or filed is None or "accn" not in o or "val" not in o:
        raise _error(ErrorKind.BAD_DATA, f"incomplete fact {taxonomy}:{tag}")
    if not isinstance(o["val"], Decimal):
        raise _error(ErrorKind.BAD_DATA, f"non-numeric value for {taxonomy}:{tag}")
    fy = o.get("fy")
    return RawFact(
        taxonomy=taxonomy,
        tag=tag,
        unit=unit,
        value=o["val"],
        period_start=_date(o.get("start")),
        period_end=end,
        fiscal_year=int(fy) if fy is not None else None,
        fiscal_period=o.get("fp"),
        form=str(o.get("form") or ""),
        filed_date=filed,
        accession=str(o["accn"]),
        frame=o.get("frame"),
    )


@dataclass(frozen=True)
class FrameRow:
    cik: int
    entity: str
    accession: str
    period_end: date
    value: Decimal


def parse_frames(payload: bytes) -> tuple[str, list[FrameRow]]:
    doc = _json(payload)
    try:
        rows = [
            FrameRow(
                int(r["cik"]),
                str(r.get("entityName", "")),
                str(r["accn"]),
                _date(r["end"]) or date.min,
                r["val"],
            )
            for r in doc["data"]
        ]
        return str(doc.get("ccp", "")), rows
    except (KeyError, TypeError, ValueError) as exc:
        raise _error(ErrorKind.BAD_DATA, f"frames malformed: {exc}") from exc


_ADDRESS_META: Final = (
    ("hq_street1", "street1"),
    ("hq_street2", "street2"),
    ("hq_city", "city"),
    ("hq_state_or_country", "state_or_country"),
    ("hq_state_or_country_description", "state_or_country_description"),
    ("hq_zip_code", "zip_code"),
)


def _address_meta(address: BusinessAddress | None) -> dict[str, str]:
    """Flat string keys for Payload.meta; empty string where the SEC gives no value."""
    return {
        key: (getattr(address, attr) or "") if address else ""
        for key, attr in _ADDRESS_META
    }


@dataclass(frozen=True)
class FilingDocument:
    content: bytes
    sha256: str
    raw_ref: str | None  # archive path, None when no archive is configured
    url: str


def filing_url(cik: int, accession: str) -> str:
    return f"{ARCHIVE_BASE}/{cik}/{accession.replace('-', '')}/"


# ------------------------------------------------------------------ provider


class SecProvider:
    """EDGAR adapter. transport, clock, limiter and user_agent are injectable."""

    id: str = PROVIDER_ID
    terms_checked: date = TERMS_CHECKED
    rate_limit: RateLimit = RATE_LIMIT

    def __init__(
        self,
        *,
        user_agent: str | None = None,
        transport: httpx.BaseTransport | None = None,
        archive: RawArchive | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        limiter: RateLimiter | None = None,
    ) -> None:
        self._ua = user_agent if user_agent is not None else load_user_agent()
        self._transport = transport
        self._archive = archive
        self._clock = clock
        self._limiter = limiter or _PROCESS_LIMITER
        self._client: httpx.Client | None = None

    def _http(self) -> httpx.Client:
        if self._client is None:
            ua = validate_user_agent(self._ua)
            self._client = httpx.Client(
                transport=self._transport,
                timeout=_TIMEOUT,
                headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"},
            )
        return self._client

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        """Keys: ``op`` = ``submissions`` | ``companyfacts`` (with ``cik``) or
        ``frames``
        (with ``taxonomy``, ``tag``, ``unit``, ``period``). Never raises."""
        try:
            return Ok(self._fetch(request))
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # convert anything unexpected at the boundary
            return Err(_error(ErrorKind.BAD_DATA, f"unexpected: {exc!r}"))

    def _fetch(self, request: Request) -> Payload:
        op = request.get("op", "")
        if op in ("submissions", "companyfacts"):
            cik = request.get("cik", "")
            if not _CIK.fullmatch(cik):
                raise _error(ErrorKind.NOT_FOUND, f"invalid CIK {cik!r}")
            padded = f"CIK{int(cik):010d}.json"
            if op == "submissions":
                body = self._get(f"/submissions/{padded}")
                return self._submissions_payload(body)
            body = self._get(f"/api/xbrl/companyfacts/{padded}")
            return self._facts_payload(body)
        if op == "frames":
            parts = {
                k: request.get(k, "") for k in ("taxonomy", "tag", "unit", "period")
            }
            checks = (_TAXONOMY, _TAG, _UNIT, _PERIOD)
            for (k, v), rx in zip(parts.items(), checks, strict=True):
                if not rx.fullmatch(v):
                    raise _error(ErrorKind.BAD_DATA, f"invalid {k} {v!r}")
            path = "/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{period}.json".format(
                **parts
            )
            return self._frames_payload(self._get(path), parts)
        raise _error(ErrorKind.BAD_DATA, f"unknown op {op!r}")

    def _get(self, path: str) -> bytes:
        client = self._http()
        self._limiter.acquire()
        try:
            url = path if path.startswith("https://") else f"{DATA_BASE}{path}"
            response = client.get(url)
        except httpx.TimeoutException as exc:
            raise _error(ErrorKind.UNAVAILABLE, f"timeout: {exc}") from exc
        except httpx.TransportError as exc:
            raise _error(ErrorKind.UNAVAILABLE, f"network: {exc}") from exc
        _raise_for_status(response.status_code)
        return response.content

    def download(self, url: str, dest: Path) -> None:
        """Stream a bulk file (e.g. a 13F data set ZIP) to ``dest`` without holding it
        in memory. Written to ``dest.part`` and renamed on success. Same User-Agent,
        shared limiter and error mapping as :meth:`_get`."""
        client = self._http()
        self._limiter.acquire()
        part = dest.with_name(dest.name + ".part")
        try:
            with client.stream("GET", url) as response:
                _raise_for_status(response.status_code)
                with part.open("wb") as fh:
                    for chunk in response.iter_bytes():
                        fh.write(chunk)
        except httpx.TimeoutException as exc:
            part.unlink(missing_ok=True)
            raise _error(ErrorKind.UNAVAILABLE, f"timeout: {exc}") from exc
        except httpx.TransportError as exc:
            part.unlink(missing_ok=True)
            raise _error(ErrorKind.UNAVAILABLE, f"network: {exc}") from exc
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        part.replace(dest)

    def _raw_ref(self, body: bytes) -> str | None:
        return (
            self._archive.store(PROVIDER_ID, body).relative_path
            if self._archive
            else None
        )

    def _flags(self, sub: Submission | None) -> frozenset[str]:
        return frozenset({"non_us_filer"}) if sub and sub.non_us_filer else frozenset()

    def _submissions_payload(self, body: bytes) -> Payload:
        sub = parse_submissions(body)
        retrieved = self._clock()
        values = tuple(
            Observation(
                source=PROVIDER_ID,
                series=f"filing:{f.form}:{f.accession}",
                as_of=f.filed_date,
                value=None,
                retrieved_at=retrieved,
                flags=frozenset({"meta_only"}) | self._flags(sub),
            )
            for f in sub.filings
        )
        meta = {
            "cik": str(sub.cik),
            "name": sub.name,
            "tickers": ",".join(sub.tickers),
            "country": sub.country or "",
            "non_us_filer": str(sub.non_us_filer).lower(),
        }
        meta.update(_address_meta(sub.business_address))
        meta["sic"] = sub.sic or ""
        return Payload(values=values, raw_ref=self._raw_ref(body), meta=meta)

    def _facts_payload(self, body: bytes) -> Payload:
        cik, facts = parse_companyfacts(body)
        retrieved = self._clock()
        values = tuple(
            Observation(
                source=PROVIDER_ID,
                series=f"{f.taxonomy}:{f.tag}:{f.unit}:{f.accession}",
                as_of=f.period_end,
                value=f.value,
                retrieved_at=retrieved,
            )
            for f in facts
        )
        return Payload(
            values=values, raw_ref=self._raw_ref(body), meta={"cik": str(cik)}
        )

    def _frames_payload(self, body: bytes, parts: Mapping[str, str]) -> Payload:
        _, rows = parse_frames(body)
        retrieved = self._clock()
        key = "{taxonomy}:{tag}:{unit}:{period}".format(**parts)
        values = tuple(
            Observation(
                source=PROVIDER_ID,
                series=f"{key}:{r.cik}:{r.accession}",
                as_of=r.period_end,
                value=r.value,
                retrieved_at=retrieved,
            )
            for r in rows
        )
        return Payload(values=values, raw_ref=self._raw_ref(body), meta={"frame": key})

    # ----- domain FilingsSource ----------------------------------------------

    def _call(self, request: Request) -> Result[Sequence[Observation], ProviderError]:
        return values_of(call_with_retry(lambda: self.fetch(request)))

    def submissions(self, cik: str) -> Result[Sequence[Observation], ProviderError]:
        return self._call({"op": "submissions", "cik": cik})

    def submissions_profile(self, cik: str) -> Result[Profile, ProviderError]:
        """Filing observations, business address and SIC code (each None if absent).

        One request, the same observations as :meth:`submissions`. The SIC code is the
        industry classification the SEC already gives every filer.
        """
        result = call_with_retry(lambda: self.fetch({"op": "submissions", "cik": cik}))
        if isinstance(result, Err):
            return Err(result.error)
        payload = result.value
        meta = {key: payload.meta.get(key) or None for key, _ in _ADDRESS_META}
        address = BusinessAddress(**{attr: meta[key] for key, attr in _ADDRESS_META})
        has_address = any(meta.values())
        sic = payload.meta.get("sic") or None
        return Ok((payload.values, address if has_address else None, sic))

    def submissions_with_address(
        self, cik: str
    ) -> Result[tuple[Sequence[Observation], BusinessAddress | None], ProviderError]:
        """Filing observations plus the filer's parsed business address (or None).

        One request, the same observations as :meth:`submissions`; the address is read
        back from the payload meta written by ``_submissions_payload``.
        """
        result = call_with_retry(lambda: self.fetch({"op": "submissions", "cik": cik}))
        if isinstance(result, Err):
            return Err(result.error)
        payload = result.value
        meta = {key: payload.meta.get(key) or None for key, _ in _ADDRESS_META}
        address = BusinessAddress(**{attr: meta[key] for key, attr in _ADDRESS_META})
        has_address = any(getattr(address, attr) for _, attr in _ADDRESS_META)
        return Ok((payload.values, address if has_address else None))

    def submissions_detail(self, cik: str) -> Result[Submission, ProviderError]:
        """The parsed submissions document, including each filing's primary document.

        Same endpoint, limiter and retry as :meth:`submissions`; this one keeps the
        fields the observation format has no room for.
        """
        if not _CIK.fullmatch(cik):
            return Err(_error(ErrorKind.NOT_FOUND, f"invalid CIK {cik!r}"))

        def once() -> Result[Submission, ProviderError]:
            try:
                body = self._get(f"/submissions/CIK{int(cik):010d}.json")
                return Ok(parse_submissions(body))
            except ProviderError as exc:
                return Err(exc)

        return call_with_retry(once)

    def fetch_filing_document(
        self, cik: str, accession: str, primary_document: str
    ) -> FilingDocument:
        """Download one filing's primary document and archive it (zstd, content-hashed).

        Raises ProviderError. The three inputs are validated before any request, so a
        stored value can never steer the URL outside the filing's own directory.
        """
        if not _CIK.fullmatch(cik):
            raise _error(ErrorKind.NOT_FOUND, f"invalid CIK {cik!r}")
        if not _ACCESSION.fullmatch(accession):
            raise _error(ErrorKind.BAD_DATA, f"invalid accession {accession!r}")
        if not _DOCUMENT.fullmatch(primary_document) or ".." in primary_document:
            raise _error(ErrorKind.BAD_DATA, f"invalid document {primary_document!r}")
        url = (
            f"{ARCHIVE_BASE}/{int(cik)}/{accession.replace('-', '')}/{primary_document}"
        )
        body = self._get(url)
        sha = hashlib.sha256(body).hexdigest()
        return FilingDocument(body, sha, self._raw_ref(body), url)

    def company_tickers(self) -> dict[str, str]:
        """SEC's ticker list as {TICKER: zero-padded CIK}. Raises ProviderError.

        SEC publishes this file at a www.sec.gov path, not the data host, so the full
        URL is passed to _get. Used to map an instrument ticker to its CIK once.
        """
        raw = self._get(COMPANY_TICKERS_URL)
        return parse_company_tickers(raw)

    def companyfacts(self, cik: str) -> Result[Sequence[Observation], ProviderError]:
        return self._call({"op": "companyfacts", "cik": cik})

    def raw_companyfacts(self, cik: str) -> tuple[int, list[RawFact]]:
        """Every XBRL fact of one filer, for storage in ``fin.reported_facts``.

        Raises ProviderError (not_found for a bad CIK, unavailable for a network
        failure, bad_data for a malformed document).
        """
        if not _CIK.fullmatch(cik):
            raise _error(ErrorKind.NOT_FOUND, f"invalid CIK {cik!r}")
        body = self._get(f"/api/xbrl/companyfacts/CIK{int(cik):010d}.json")
        return parse_companyfacts(body)

    def frames(
        self, tag: str, unit: str, period: str
    ) -> Result[Sequence[Observation], ProviderError]:
        request = {"op": "frames", "taxonomy": "us-gaap", "tag": tag, "unit": unit}
        return self._call({**request, "period": period})
