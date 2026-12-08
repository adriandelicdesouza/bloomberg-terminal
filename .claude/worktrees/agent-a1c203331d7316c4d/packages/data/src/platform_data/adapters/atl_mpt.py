"""Atlanta Fed Market Probability Tracker adapter (issue #89, spec D7/D7a/D7c).

Implements the ``RateProbSource`` role as a :class:`~platform_data.provider.Provider`.
The tracker publishes one workbook (``mpt_histdata.xlsx``) whose ``DATA`` sheet is in
long form: ``date, reference_start, target_range, field, value``. ``reference_start``
is the start of the 3-month SOFR window that the CME 3-month SOFR options refer to.
Rates are in basis points and probabilities in percent.

Verified ``TERMS_CHECKED = 2026-12-06``:

- https://www.atlantafed.org/research-and-data/data/market-probability-tracker
  (download links ``mpt_histdata.xlsx`` and ``mpt_source.zip``; no API, no key)
- https://www.atlantafed.org/en/terms-of-use
  Bank content may be reproduced for non-commercial use with attribution. Modifying,
  distributing or publishing it is not permitted. This adapter is for personal
  research only: nothing is redistributed, and the Atlanta Fed is named as the source.

Rate limit: one workbook download per request, held to 0.5 requests per second.

The workbook is parsed with the standard library (zipfile and ElementTree), so no
spreadsheet dependency is added (O15). A blank value is ``value=None`` with the
``missing`` flag. A structural problem in the workbook is ``BAD_DATA``, never a
partial result.
"""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Final

import httpx

from platform_data.provider import (
    ErrorKind,
    Observation,
    Payload,
    ProviderError,
    RateLimit,
    Request,
)
from platform_data.result import Err, Ok, Result

TERMS_CHECKED: Final = date(2026, 12, 6)
TERMS_URLS: Final = (
    "https://www.atlantafed.org/research-and-data/data/market-probability-tracker",
    "https://www.atlantafed.org/en/terms-of-use",
)
WORKBOOK_URL: Final = (
    "https://www.atlantafed.org/-/media/Project/Atlanta/FRBA/Documents/"
    "research-and-data/data/market-probability-tracker/mpt_histdata.xlsx"
)
PROVIDER_ID: Final = "atl_mpt"
USER_AGENT: Final = "platform-data/0.0 (research)"

_SML: Final = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL: Final = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_EXCEL_EPOCH: Final = date(1899, 12, 30)
_HEADERS: Final = ("date", "reference_start", "target_range", "field", "value")
_MAX_WORKBOOK_BYTES: Final = 50 * 1024 * 1024


def _bad(message: str) -> Err[ProviderError]:
    return Err(ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, message))


def _parse_day(text: str) -> date:
    """ISO date, or an Excel serial day number as stored in the workbook."""
    text = text.strip()
    if "-" in text:
        return date.fromisoformat(text)
    return _EXCEL_EPOCH + timedelta(days=int(Decimal(text)))


def _column_index(reference: str) -> int:
    """Zero-based column from an A1-style cell reference such as ``C7``."""
    column = 0
    for char in reference:
        if not char.isalpha():
            break
        column = column * 26 + (ord(char.upper()) - ord("A") + 1)
    return column - 1


def _data_sheet_rows(workbook: bytes) -> list[list[str | None]]:
    """Cell text of the ``DATA`` sheet, one list per row, None for empty cells."""
    with zipfile.ZipFile(io.BytesIO(workbook)) as archive:
        names = set(archive.namelist())
        workbook_xml = ET.fromstring(archive.read("xl/workbook.xml"))
        rels_xml = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))

        rel_id = next(
            (
                s.get(_REL)
                for s in workbook_xml.iter(f"{_SML}sheet")
                if s.get("name") == "DATA"
            ),
            None,
        )
        if rel_id is None:
            raise ValueError("workbook has no DATA sheet")
        target = next(
            (r.get("Target") for r in rels_xml if r.get("Id") == rel_id), None
        )
        if target is None:
            raise ValueError("DATA sheet relationship not found")
        sheet_path = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
        if sheet_path not in names:
            raise ValueError("DATA sheet part missing")

        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            sst = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in sst.iter(f"{_SML}si"):
                shared.append("".join(t.text or "" for t in item.iter(f"{_SML}t")))

        sheet = ET.fromstring(archive.read(sheet_path))
        rows: list[list[str | None]] = []
        for row in sheet.iter(f"{_SML}row"):
            cells: dict[int, str | None] = {}
            for cell in row.findall(f"{_SML}c"):
                value_el = cell.find(f"{_SML}v")
                text: str | None
                if value_el is None or value_el.text is None:
                    text = None
                elif cell.get("t") == "s":
                    text = shared[int(value_el.text)]
                else:
                    text = value_el.text
                cells[_column_index(cell.get("r", "A1"))] = text
            if cells:
                rows.append([cells.get(i) for i in range(max(cells) + 1)])
        return rows


def parse_workbook(
    workbook: bytes,
    *,
    retrieved_at: datetime,
    reference_start: date | None = None,
) -> Result[Payload, ProviderError]:
    """Parse the ``DATA`` sheet into observations.

    With ``reference_start`` only that window is returned (NOT_FOUND when absent).
    Without it, the rows of the latest observation date are returned.
    """
    try:
        rows = _data_sheet_rows(workbook)
    except (zipfile.BadZipFile, ET.ParseError, KeyError, ValueError, IndexError) as exc:
        return _bad(f"cannot read workbook: {exc}")
    if len(rows) < 2:
        return _bad("DATA sheet has no observations")

    header = [(h or "").strip() for h in rows[0]]
    if any(name not in header for name in _HEADERS):
        return _bad(f"DATA header lacks required columns: {header}")
    col = {name: header.index(name) for name in _HEADERS}

    parsed: list[tuple[date, date, str, str, str | None]] = []
    for number, row in enumerate(rows[1:], start=2):
        values = {
            name: (row[col[name]] if col[name] < len(row) else None)
            for name in _HEADERS
        }
        if not values["date"] or not values["reference_start"]:
            return _bad(f"row {number} lacks a date or reference_start")
        if not values["target_range"] or not values["field"]:
            return _bad(f"row {number} lacks target_range or field")
        try:
            as_of = _parse_day(values["date"] or "")
            window = _parse_day(values["reference_start"] or "")
        except (ValueError, ArithmeticError) as exc:
            return _bad(f"row {number} has a bad date: {exc}")
        parsed.append(
            (
                as_of,
                window,
                values["target_range"].strip(),
                values["field"].strip(),
                values["value"],
            )
        )

    if reference_start is None:
        as_of_latest = max(p[0] for p in parsed)
        selected = [p for p in parsed if p[0] == as_of_latest]
        window_meta = "latest"
    else:
        selected = [p for p in parsed if p[1] == reference_start]
        if not selected:
            return Err(
                ProviderError(
                    PROVIDER_ID,
                    ErrorKind.NOT_FOUND,
                    f"no rows for reference_start {reference_start.isoformat()}",
                )
            )
        window_meta = reference_start.isoformat()

    observations: list[Observation] = []
    for as_of, window, target, field, raw_value in selected:
        value: Decimal | None
        flags: frozenset[str] = frozenset()
        if raw_value is None or raw_value.strip() == "":
            value = None
            flags = frozenset({"missing"})
        else:
            try:
                value = Decimal(raw_value.strip())
            except InvalidOperation:
                return _bad(f"non-numeric value {raw_value!r} for {field}")
        observations.append(
            Observation(
                source=PROVIDER_ID,
                series=f"MPT|{window.isoformat()}|{target}|{field}",
                as_of=as_of,
                value=value,
                retrieved_at=retrieved_at,
                flags=flags,
            )
        )
    meta = {
        "terms_checked": TERMS_CHECKED.isoformat(),
        "reference_start": window_meta,
        "units": "rate_bps, prob_pct",
    }
    return Ok(Payload(values=tuple(observations), raw_ref=None, meta=meta))


class AtlMptProvider:
    """Atlanta Fed Market Probability Tracker. Implements ``Provider``.

    ``request`` keys: ``reference_start`` (ISO date, optional). Without it the rows for
    the latest observation date are returned.
    """

    id: str = PROVIDER_ID
    terms_checked: date = TERMS_CHECKED
    rate_limit: RateLimit = RateLimit(per_second=0.5)

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        url: str = WORKBOOK_URL,
    ) -> None:
        self._client = httpx.Client(
            transport=transport,
            timeout=30.0,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=False,
        )
        self._clock = clock
        self._url = url

    def close(self) -> None:
        self._client.close()

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        reference_start: date | None = None
        if "reference_start" in request:
            try:
                reference_start = date.fromisoformat(request["reference_start"])
            except ValueError:
                return _bad(f"bad reference_start {request['reference_start']!r}")
        try:
            response = self._client.get(self._url)
        except httpx.HTTPError as exc:
            return Err(ProviderError(PROVIDER_ID, ErrorKind.UNAVAILABLE, str(exc)))

        status = response.status_code
        if status == 429:
            return Err(ProviderError(PROVIDER_ID, ErrorKind.RATE_LIMITED, "HTTP 429"))
        if status == 404:
            return Err(ProviderError(PROVIDER_ID, ErrorKind.NOT_FOUND, "HTTP 404"))
        if status in (401, 403):
            return Err(ProviderError(PROVIDER_ID, ErrorKind.TERMS, f"HTTP {status}"))
        if status != 200:
            return Err(
                ProviderError(PROVIDER_ID, ErrorKind.UNAVAILABLE, f"HTTP {status}")
            )
        if len(response.content) > _MAX_WORKBOOK_BYTES:
            return _bad("workbook exceeds size limit")
        return parse_workbook(
            response.content,
            retrieved_at=self._clock(),
            reference_start=reference_start,
        )
