"""Damodaran datasets: implied equity risk premium (ERP) and industry betas (issue #93).

Source: Aswath Damodaran, NYU Stern. Implements the reference-data slice of
:class:`platform_data.interfaces.ReferenceDataSource`.

Endpoints (HTML tables published on the dataset pages; the Excel downloads on the
same pages are not used, so no spreadsheet parser is needed):

- ERP: https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histimpl.html
- Industry betas: https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/Betas.html

terms_checked: 2026-12-06 (date(2026, 12, 6)).
TERMS_URLS:
  https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histimpl.html
  https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/Betas.html
  https://pages.stern.nyu.edu/~adamodar/New_Home_Page/home.htm
Terms verdict: no terms-of-use or licence page was found on the dataset pages. The
author's public statements permit reuse of the compiled datasets. The underlying data
partly comes from licensed third-party providers, which may restrict redistribution.
This adapter fetches a few pages for personal research, does not redistribute them,
and records the date of each dataset.
Rate limit used: 1 request every 5 seconds (RateLimit(per_second=0.2)). The data is
published annually, so a request is made only when a caller asks for it.

Provenance: ``as_of`` is 31 December of the listed year for ERP rows (the page gives
only the year and the publication month). For betas it is the first day of the month
named on the page ("Date : January 2026"). ``source`` is ``"damodaran"``.
Blank or ``NA`` cells become ``Observation(value=None)`` with flag ``no_value``. They
are never filled with a fake value.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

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
from platform_data.retry import call_with_retry

TERMS_CHECKED = date(2026, 12, 6)
TERMS_URLS = (
    "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histimpl.html",
    "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/Betas.html",
    "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/home.htm",
)
PROVIDER_ID = "damodaran"
RATE = RateLimit(per_second=0.2)

ERP_URL = "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histimpl.html"
BETAS_URL = "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/Betas.html"

# dataset -> (url, header cell that identifies the table, column map)
# column map: series-name suffix -> header text (whitespace-normalised)
_DATASETS: Mapping[str, tuple[str, str, Mapping[str, str]]] = {
    "erp": (
        ERP_URL,
        "Year",
        {"erp.implied_fcfe": "Implied ERP (FCFE)"},
    ),
    "industry_betas": (
        BETAS_URL,
        "Industry Name",
        {
            "beta.levered": "Beta",
            "beta.unlevered_cash_corrected": "Unlevered beta corrected for cash",
        },
    ),
}

_DATE_RE = re.compile(r"Date\s*:\s*([A-Za-z]+ \d{4})|as of ([A-Za-z]+ \d{4})")
_MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ],
        start=1,
    )
}


class _TableParser(HTMLParser):
    """Collects every table as a list of rows of cell text, plus the page text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self.text: list[str] = []
        self._table_depth = 0
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self._table_depth += 1
            if self._table_depth == 1:
                self.tables.append([])
        elif tag == "tr" and self._table_depth:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(_norm(" ".join(self._cell)))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.tables[-1].append(self._row)
            self._row = None
        elif tag == "table" and self._table_depth:
            self._table_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)
        self.text.append(data)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


@dataclass(frozen=True, slots=True)
class _Parsed:
    observations: tuple[Observation, ...]
    as_of_month: date


def _bad(provider: str, message: str) -> Err[ProviderError]:
    return Err(ProviderError(provider, ErrorKind.BAD_DATA, message))


def _parse_number(cell: str) -> tuple[Decimal | None, bool]:
    """Return (value, ok): blank or NA gives (None, True); junk gives (None, False)."""
    text = cell.strip()
    if text in ("", "NA", "n/a", "NaN"):
        return None, True
    is_pct = text.endswith("%")
    if is_pct:
        text = text[:-1]
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None, False
    return (value / 100 if is_pct else value), True


def _page_month(text: str) -> date | None:
    m = _DATE_RE.search(_norm(text))
    if not m:
        return None
    month_year = m.group(1) or m.group(2)
    month_name, year = month_year.split()
    if month_name not in _MONTHS:
        return None
    return date(int(year), _MONTHS[month_name], 1)


def parse_dataset(
    dataset: str, body: str, retrieved_at: datetime
) -> Result[_Parsed, ProviderError]:
    """Parse a Damodaran dataset page (pure, no network). Junk gives Err(BAD_DATA)."""
    _url, header_key, columns = _DATASETS[dataset]
    parser = _TableParser()
    parser.feed(body)
    parser.close()

    table = next(
        (t for t in parser.tables if t and header_key in t[0]),
        None,
    )
    if table is None:
        return _bad(PROVIDER_ID, f"{dataset}: table with '{header_key}' not found")
    header = table[0]
    as_of_month = _page_month("".join(parser.text))
    if as_of_month is None:
        return _bad(PROVIDER_ID, f"{dataset}: dataset date not found on page")
    missing = [h for h in columns.values() if h not in header]
    if missing:
        return _bad(PROVIDER_ID, f"{dataset}: missing columns {missing}")
    idx = {name: header.index(h) for name, h in columns.items()}
    label_idx = 0

    observations: list[Observation] = []
    for row in table[1:]:
        if not any(row):  # spacer rows at the bottom of the published tables
            continue
        if len(row) < len(header):
            return _bad(PROVIDER_ID, f"{dataset}: short row {row[:2]!r}")
        if dataset == "erp":
            try:
                year = int(row[label_idx])
            except ValueError:
                return _bad(PROVIDER_ID, f"{dataset}: bad year {row[label_idx]!r}")
            as_of = date(year, 12, 31)
        else:
            as_of = as_of_month
            name = row[label_idx]
            if not name:
                return _bad(PROVIDER_ID, f"{dataset}: empty industry name")
        for suffix, col in idx.items():
            value, ok = _parse_number(row[col])
            if not ok:
                return _bad(
                    PROVIDER_ID,
                    f"{dataset}: non-numeric {row[col]!r} in {header[col]!r}",
                )
            series_key = row[label_idx] if dataset != "erp" else ""
            series = f"damodaran.{suffix}"
            if series_key:
                series = f"{series}.{series_key}"
            observations.append(
                Observation(
                    source=PROVIDER_ID,
                    series=series,
                    as_of=as_of,
                    value=value,
                    retrieved_at=retrieved_at,
                    flags=frozenset() if value is not None else frozenset({"no_value"}),
                )
            )
    if not observations:
        return _bad(PROVIDER_ID, f"{dataset}: no data rows")
    return Ok(_Parsed(tuple(observations), as_of_month))


class DamodaranSource:
    """Damodaran reference data behind the :class:`Provider` protocol.

    ``fetch({"dataset": "erp" | "industry_betas"})`` returns ``Ok(Payload)`` or
    ``Err(ProviderError)``. ``erp()`` and ``industry_betas()`` implement
    :class:`ReferenceDataSource`; they raise :class:`ProviderError` on failure.
    """

    id = PROVIDER_ID
    terms_checked = TERMS_CHECKED
    rate_limit = RATE

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        limiter: RateLimiter | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._client = client or httpx.Client(
            headers={"User-Agent": "platform-data/0.0 (personal research)"},
            timeout=30.0,
        )
        self._clock = clock
        self._limiter = limiter or RateLimiter(RATE)
        self._sleep = sleep

    def _get(self, dataset: str) -> Result[str, ProviderError]:
        url = _DATASETS[dataset][0]
        self._limiter.acquire()
        try:
            response = self._client.get(url)
        except httpx.TimeoutException as exc:
            return Err(ProviderError(PROVIDER_ID, ErrorKind.UNAVAILABLE, str(exc)))
        except httpx.TransportError as exc:
            return Err(ProviderError(PROVIDER_ID, ErrorKind.UNAVAILABLE, str(exc)))
        status = response.status_code
        if status == 200:
            return Ok(response.text)
        if status == 429:
            kind = ErrorKind.RATE_LIMITED
        elif status in (404, 410):
            kind = ErrorKind.NOT_FOUND
        else:
            kind = ErrorKind.UNAVAILABLE
        return Err(ProviderError(PROVIDER_ID, kind, f"HTTP {status} for {url}"))

    def _fetch_once(self, dataset: str) -> Result[Payload, ProviderError]:
        fetched = self._get(dataset)
        if isinstance(fetched, Err):
            return fetched
        retrieved_at = self._clock()
        parsed = parse_dataset(dataset, fetched.value, retrieved_at)
        if isinstance(parsed, Err):
            return parsed
        return Ok(
            Payload(
                values=parsed.value.observations,
                meta={
                    "dataset": dataset,
                    "url": _DATASETS[dataset][0],
                    "dataset_date": parsed.value.as_of_month.isoformat(),
                    "terms_checked": TERMS_CHECKED.isoformat(),
                },
            )
        )

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        dataset = request.get("dataset", "")
        if dataset not in _DATASETS:
            return Err(
                ProviderError(PROVIDER_ID, ErrorKind.NOT_FOUND, f"dataset {dataset!r}")
            )
        if self._sleep is None:
            return call_with_retry(lambda: self._fetch_once(dataset))
        return call_with_retry(lambda: self._fetch_once(dataset), sleep=self._sleep)

    def _values_or_raise(self, dataset: str) -> Sequence[Observation]:
        result = self.fetch({"dataset": dataset})
        if isinstance(result, Err):
            raise result.error
        return result.value.values

    def erp(self) -> Sequence[Observation]:
        return self._values_or_raise("erp")

    def industry_betas(self) -> Sequence[Observation]:
        return self._values_or_raise("industry_betas")
