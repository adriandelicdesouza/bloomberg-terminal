"""Ken French data library adapter: Fama-French factors and momentum (spec 05, D7).

Source: Kenneth R. French data library, zip CSV downloads.

* Library page: https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html
* Downloads: https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/<file>.zip

``TERMS_CHECKED`` is the date the terms, endpoints and rate guidance were last verified.
The library page carries a copyright notice (Fama and French) and no usage restriction,
no API key and no published rate limit. The adapter uses ``RATE_LIMIT`` (one request
every two seconds), which is conservative for a few files a day.

Request keys: ``model`` in {``ff3``, ``ff5``, ``mom``} and ``freq`` in {``monthly``,
``daily``}. Each fetch downloads one zip and returns one :class:`Observation` per
(period, column). Values are percent returns as published (``2.89`` means 2.89%).
``as_of`` is the period end: the last day of the month for monthly files, the trading
day for daily files. ``-99.99`` and ``-999`` mean missing: they become ``value=None``
with the ``missing`` flag, never a fabricated number.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation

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
from platform_data.result import Err, Ok, Result

TERMS_CHECKED = date(2026, 12, 6)
TERMS_URLS = (
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html",
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip",
)
RATE_LIMIT = RateLimit(per_second=0.5)

PROVIDER_ID = "ken_french"
BASE_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
USER_AGENT = "platform-data-research/0.1"
MISSING_MARKERS = frozenset({Decimal("-99.99"), Decimal("-999")})

# (model, freq) -> zip file name on the library.
DATASETS: Mapping[tuple[str, str], str] = {
    ("ff3", "monthly"): "F-F_Research_Data_Factors_CSV.zip",
    ("ff3", "daily"): "F-F_Research_Data_Factors_daily_CSV.zip",
    ("ff5", "monthly"): "F-F_Research_Data_5_Factors_2x3_CSV.zip",
    ("ff5", "daily"): "F-F_Research_Data_5_Factors_2x3_daily_CSV.zip",
    ("mom", "monthly"): "F-F_Momentum_Factor_CSV.zip",
    ("mom", "daily"): "F-F_Momentum_Factor_daily_CSV.zip",
}

_MONTHLY_DATE = re.compile(r"^\d{6}$")
_DAILY_DATE = re.compile(r"^\d{8}$")


def _err(kind: ErrorKind, message: str) -> Err[ProviderError]:
    return Err(ProviderError(PROVIDER_ID, kind, message))


def _month_end(year: int, month: int) -> date:
    first_next = date(year + (month == 12), month % 12 + 1, 1)
    return first_next - timedelta(days=1)


def parse_csv(
    text: str, freq: str
) -> tuple[list[str], list[tuple[date, list[Decimal | None]]]]:
    """Parse the first data block of a library CSV.

    Returns the column names and ``(as_of, values)`` rows. The block starts at the first
    header line that begins with a comma and ends at the first blank line after data.
    The annual block that follows is ignored. Raises ``ValueError`` on malformed data.
    """
    date_re = _DAILY_DATE if freq == "daily" else _MONTHLY_DATE
    lines = text.splitlines()
    header_idx = None
    for i, line in enumerate(lines):
        if line.startswith(",") and len(line.split(",")) > 1:
            header_idx = i
            break
    if header_idx is None:
        raise ValueError("no header line found")
    columns = [c.strip() for c in lines[header_idx].split(",")[1:]]
    if not columns or any(not c for c in columns):
        raise ValueError("empty column name in header")

    rows: list[tuple[date, list[Decimal | None]]] = []
    for line in lines[header_idx + 1 :]:
        if not line.strip():
            break
        fields = [f.strip() for f in line.split(",")]
        if not date_re.match(fields[0]):
            raise ValueError(f"unexpected row in data block: {line[:40]!r}")
        if len(fields) != len(columns) + 1:
            raise ValueError(f"row width {len(fields)} does not match header")
        raw = fields[0]
        if freq == "daily":
            as_of = datetime.strptime(raw, "%Y%m%d").date()
        else:
            year, month = int(raw[:4]), int(raw[4:])
            if not 1 <= month <= 12:
                raise ValueError(f"invalid month in {raw!r}")
            as_of = _month_end(year, month)
        values: list[Decimal | None] = []
        for cell in fields[1:]:
            try:
                number = Decimal(cell)
            except InvalidOperation as exc:
                raise ValueError(f"non-numeric value {cell!r}") from exc
            values.append(None if number in MISSING_MARKERS else number)
        rows.append((as_of, values))
    if not rows:
        raise ValueError("data block is empty")
    return columns, rows


class KenFrenchProvider:
    """Provider for Ken French factor files (implements ``Provider``)."""

    id = PROVIDER_ID
    terms_checked = TERMS_CHECKED
    rate_limit = RATE_LIMIT

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        archive: RawArchive | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client or httpx.Client(
            base_url=BASE_URL,
            headers={"User-Agent": USER_AGENT},
            timeout=30.0,
            follow_redirects=True,
        )
        self._archive = archive
        self._clock = clock

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        model = request.get("model", "")
        freq = request.get("freq", "")
        filename = DATASETS.get((model, freq))
        if filename is None:
            return _err(ErrorKind.NOT_FOUND, f"unknown model/freq {model!r}/{freq!r}")
        try:
            response = self._client.get(filename)
        except httpx.HTTPError as exc:
            return _err(ErrorKind.UNAVAILABLE, f"request failed: {type(exc).__name__}")

        status = response.status_code
        if status == 429:
            return _err(ErrorKind.RATE_LIMITED, "HTTP 429")
        if status == 404:
            return _err(ErrorKind.NOT_FOUND, f"{filename} not found")
        if status >= 500:
            return _err(ErrorKind.UNAVAILABLE, f"HTTP {status}")
        if status != 200:
            return _err(ErrorKind.UNAVAILABLE, f"unexpected HTTP {status}")

        body = response.content
        retrieved_at = self._clock()
        raw_ref = None
        if self._archive is not None:
            raw_ref = self._archive.store(PROVIDER_ID, body).relative_path

        try:
            text = _read_zip_csv(body)
            columns, rows = parse_csv(text, freq)
        except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, ValueError) as exc:
            return _err(ErrorKind.BAD_DATA, f"{filename}: {exc}")

        series_prefix = f"{model}_{freq}"
        observations = []
        for as_of, values in rows:
            for column, value in zip(columns, values, strict=True):
                flags = frozenset({"missing"}) if value is None else frozenset()
                observations.append(
                    Observation(
                        source=PROVIDER_ID,
                        series=f"{series_prefix}.{column}",
                        as_of=as_of,
                        value=value,
                        retrieved_at=retrieved_at,
                        vintage=None,
                        flags=flags,
                    )
                )
        return Ok(
            Payload(
                values=tuple(observations),
                raw_ref=raw_ref,
                meta={"file": filename, "units": "percent"},
            )
        )

    # ----------------------------------------------------------- FactorSource

    def factors(
        self, model: str, freq: str
    ) -> Result[Sequence[Observation], ProviderError]:
        """One Observation per (period, factor column); percent returns."""
        return values_of(self.fetch({"model": model, "freq": freq}))


def _read_zip_csv(body: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        members = [n for n in archive.namelist() if n.lower().endswith(".csv")]
        if len(members) != 1:
            raise ValueError(f"expected one CSV in zip, found {len(members)}")
        return archive.read(members[0]).decode("latin-1")
