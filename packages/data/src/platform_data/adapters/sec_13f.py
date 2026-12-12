"""SEC Form 13F institutional holdings from the quarterly data sets.

(Issue #84; D7, D36.)

Terms: the SEC EDGAR terms checked in :mod:`platform_data.adapters.sec` (2026-12-06):
declared User-Agent, fair-access rate cap (shared limiter), public reuse with the SEC
cited as source. One ZIP per data set is downloaded once and reused from ``cache_dir``.

Endpoint: the data set ZIP is passed in as ``dataset_url`` by the caller. Checked
2026-12-07 on https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets:
the pattern is ``/files/structureddata/data/form-13f-data-sets/{year}q{n}_form13f.zip``
for older sets. Since March 2024 the sets cover three-month spans ending in February,
May, August and November (for example ``01sep2025-30nov2025_form13f.zip``), and the
newest set is under ``/files/datastandardsinnovation/``. The caller must name the exact
file.

OPEN POINTS (not verified; the SEC's 13F data set PDF was not readable here):
- TSV column names are taken from the SEC's 13F data set documentation. A missing
  column is a ``bad_data`` error, so a mismatch fails loudly, never silently.
- VALUE unit: the 2022 Form 13F amendments require values rounded to the nearest
  dollar for filings made on or after 2023-01-03; earlier filings report thousands.
  ``value`` is always whole US dollars: pre-2023 values are multiplied by 1,000 and
  flagged ``value_from_thousands``.
A live test (``@pytest.mark.live``) is the check for both.

Scan: the ZIP is streamed to disk (never held in memory). ``INFOTABLE.tsv`` is read row
by row and only rows whose CUSIP is in the requested set are kept. The much smaller
``SUBMISSION.tsv`` and ``COVERPAGE.tsv`` are then read to fill in filer and period data
for those accessions only. Dates are ``DD-MON-YYYY``. Rows are read as TSV (no quoting).

Identifiers: the adapter does not invent CUSIPs. ``instrument_cusips`` maps an
instrument id to the CUSIP entered in ``ref.instrument_identifiers`` (source=manual).
An unmapped instrument is ``not_found``.
"""

from __future__ import annotations

import csv
import io
import re
import tempfile
import zipfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Final

from platform_data.adapters.sec import SecProvider, _error
from platform_data.provider import ErrorKind, ProviderError
from platform_data.records import Holding13F
from platform_data.result import Err, Ok, Result

PROVIDER_ID: Final = "sec_13f_datasets"
SOURCE_LABEL: Final = "sec_edgar_13f"
_CUSIP = re.compile(r"^[0-9A-Z]{9}$")
_DATE_FMT: Final = "%d-%b-%Y"

INFOTABLE_COLS: Final = (
    "ACCESSION_NUMBER",
    "CUSIP",
    "VALUE",
    "SSHPRNAMT",
    "SSHPRNAMTTYPE",
    "PUTCALL",
    "NAMEOFISSUER",
)
SUBMISSION_COLS: Final = (
    "ACCESSION_NUMBER",
    "FILING_DATE",
    "SUBMISSIONTYPE",
    "CIK",
    "PERIODOFREPORT",
)
# Filings made on or after this date report VALUE in whole dollars (thousands before).
DOLLAR_VALUES_FROM: Final = date(2023, 1, 3)
# SEC EDGAR terms checked (see the module docstring; same check as sec.py).
TERMS_CHECKED: Final = date(2026, 12, 6)
COVERPAGE_COLS: Final = ("ACCESSION_NUMBER", "FILINGMANAGER_NAME")


def _rows(
    zf: zipfile.ZipFile, member: str, required: Sequence[str]
) -> Iterator[dict[str, str]]:
    """Stream one TSV member as dicts. Raises ``bad_data`` on a missing column."""
    with zf.open(member) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
        reader = csv.DictReader(text, delimiter="\t", quoting=csv.QUOTE_NONE)
        fields = set(reader.fieldnames or ())
        missing = [c for c in required if c not in fields]
        if missing:
            raise _error(ErrorKind.BAD_DATA, f"{member}: missing columns {missing}")
        for row in reader:
            yield {k: (v or "").strip() for k, v in row.items() if k is not None}


def _date(raw: str, what: str) -> date:
    try:
        return datetime.strptime(raw, _DATE_FMT).date()
    except ValueError as exc:
        raise _error(ErrorKind.BAD_DATA, f"bad {what} date {raw!r}") from exc


def _dec(raw: str, what: str) -> Decimal | None:
    if raw == "":
        return None
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise _error(ErrorKind.BAD_DATA, f"bad {what} {raw!r}") from exc


def _members(zf: zipfile.ZipFile) -> dict[str, str]:
    found: dict[str, str] = {}
    for name in zf.namelist():
        stem = name.rsplit("/", 1)[-1]
        if stem.upper().endswith(".TSV"):
            found[stem.upper()[:-4]] = name
    for needed in ("INFOTABLE", "SUBMISSION", "COVERPAGE"):
        if needed not in found:
            raise _error(ErrorKind.BAD_DATA, f"data set has no {needed}.tsv")
    return found


def scan_dataset(
    zip_path: Path,
    cusip: str,
    *,
    instrument: str,
    source_url: str,
    retrieved_at: datetime,
) -> list[Holding13F]:
    """All 13F lines for ``cusip`` in one data set ZIP. Never raises (returns Err)."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            members = _members(zf)
            hits = [
                r
                for r in _rows(zf, members["INFOTABLE"], INFOTABLE_COLS)
                if r["CUSIP"].upper() == cusip
            ]
            if not hits:
                return []
            accessions = {r["ACCESSION_NUMBER"] for r in hits}
            subs = {
                r["ACCESSION_NUMBER"]: r
                for r in _rows(zf, members["SUBMISSION"], SUBMISSION_COLS)
                if r["ACCESSION_NUMBER"] in accessions
            }
            covers = {
                r["ACCESSION_NUMBER"]: r
                for r in _rows(zf, members["COVERPAGE"], COVERPAGE_COLS)
                if r["ACCESSION_NUMBER"] in accessions
            }
    except zipfile.BadZipFile as exc:
        raise _error(ErrorKind.BAD_DATA, f"data set is not a ZIP: {exc}") from exc

    out: list[Holding13F] = []
    for r in hits:
        acc = r["ACCESSION_NUMBER"]
        sub = subs.get(acc)
        if sub is None:
            raise _error(ErrorKind.BAD_DATA, f"no SUBMISSION row for {acc}")
        cover = covers.get(acc)
        flags: set[str] = set()
        if cover is None:
            flags.add("no_coverpage")
        if sub["SUBMISSIONTYPE"].endswith("/A"):
            flags.add("amendment")
        value = _dec(r["VALUE"], "VALUE")
        filed = _date(sub["FILING_DATE"], "FILING_DATE")
        if value is None:
            flags.add("missing")
        elif filed < DOLLAR_VALUES_FROM:
            value = value * 1000
            flags.add("value_from_thousands")
        if r["PUTCALL"]:
            flags.add("put_call")
        out.append(
            Holding13F(
                source=SOURCE_LABEL,
                cusip=cusip,
                instrument=instrument,
                filer_cik=sub["CIK"].zfill(10),
                filer_name=(cover or {}).get("FILINGMANAGER_NAME") or None,
                accession=acc,
                form_type=sub["SUBMISSIONTYPE"],
                period=_date(sub["PERIODOFREPORT"], "PERIODOFREPORT"),
                filed=filed,
                shares=_dec(r["SSHPRNAMT"], "SSHPRNAMT"),
                shares_type=r["SSHPRNAMTTYPE"] or None,
                put_call=r["PUTCALL"] or None,
                value=value,
                source_url=source_url,
                retrieved_at=retrieved_at,
                flags=frozenset(flags),
            )
        )
    return out


_SUFFIXES: Final = frozenset(
    "INC CORP CORPORATION CO COMPANY LTD LIMITED PLC LLC LP NV SA AG THE".split()
)
_MIN_NAME_ROWS: Final = 3
_MIN_NAME_SHARE: Final = Decimal("0.8")


def normalize_issuer(name: str) -> str:
    """Upper-case, punctuation-free issuer name without corporate suffixes."""
    tokens = re.sub(r"[^A-Z0-9 ]", " ", name.upper()).split()
    return " ".join(t for t in tokens if t not in _SUFFIXES)


def find_cusip_by_issuer(zip_path: Path, issuer_name: str) -> tuple[str, int] | None:
    """CUSIP the 13F filers use for ``issuer_name``, or None when it is not clear.

    A derived link, not a fact from the SEC: an INFOTABLE line matches when its
    normalised ``NAMEOFISSUER`` equals the normalised name. The answer is returned
    only when at least ``_MIN_NAME_ROWS`` lines match and one valid CUSIP holds at
    least 80% of them (a name shared by several securities stays unresolved, never
    guessed). Returns ``(cusip, matching_rows)``.
    """
    wanted = normalize_issuer(issuer_name)
    if not wanted:
        return None
    counts: dict[str, int] = {}
    try:
        with zipfile.ZipFile(zip_path) as zf:
            members = _members(zf)
            for r in _rows(zf, members["INFOTABLE"], INFOTABLE_COLS):
                cusip = r["CUSIP"].upper()
                if (
                    _CUSIP.fullmatch(cusip)
                    and normalize_issuer(r["NAMEOFISSUER"]) == wanted
                ):
                    counts[cusip] = counts.get(cusip, 0) + 1
    except zipfile.BadZipFile as exc:
        raise _error(ErrorKind.BAD_DATA, f"data set is not a ZIP: {exc}") from exc
    total = sum(counts.values())
    if total < _MIN_NAME_ROWS:
        return None
    cusip, n = max(counts.items(), key=lambda kv: kv[1])
    if Decimal(n) / Decimal(total) < _MIN_NAME_SHARE:
        return None
    return cusip, total


class Form13FSource:
    """OwnershipSource.holdings_13f over one SEC 13F data set.

    ``instrument_cusips`` maps instrument id to CUSIP (manual, from
    ``ref.instrument_identifiers``). ``sec`` supplies the User-Agent, HTTP client
    and the shared rate limiter. With ``cache_dir`` the ZIP is downloaded once and
    reused; without it the ZIP is a temporary file removed after each call.
    """

    def __init__(
        self,
        sec: SecProvider,
        *,
        dataset_url: str,
        instrument_cusips: Mapping[str, str],
        cache_dir: Path | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._sec = sec
        self._url = dataset_url
        self._cusips = dict(instrument_cusips)
        self._cache = cache_dir
        self._clock = clock or sec._clock

    def _dataset(self, workdir: Path) -> Path:
        name = self._url.rsplit("/", 1)[-1]
        if self._cache is None:
            dest = workdir / name
        else:
            self._cache.mkdir(parents=True, exist_ok=True)
            dest = self._cache / name
        if not dest.exists():
            self._sec.download(self._url, dest)
        return dest

    def holdings(self, instrument: str) -> list[Holding13F]:
        cusip = self._cusips.get(instrument)
        if cusip is None:
            raise _error(ErrorKind.NOT_FOUND, f"no CUSIP recorded for {instrument!r}")
        if not _CUSIP.fullmatch(cusip):
            raise _error(ErrorKind.BAD_DATA, f"malformed CUSIP for {instrument!r}")
        retrieved = self._clock().astimezone(UTC)
        with tempfile.TemporaryDirectory() as tmp:
            path = self._dataset(Path(tmp))
            return scan_dataset(
                path,
                cusip,
                instrument=instrument,
                source_url=self._url,
                retrieved_at=retrieved,
            )

    def holdings_13f(
        self, instrument: str
    ) -> Result[Sequence[Holding13F], ProviderError]:
        """Never raises: every failure comes back as ``Err(ProviderError)``."""
        try:
            return Ok(self.holdings(instrument))
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # convert anything unexpected at the boundary
            return Err(_error(ErrorKind.BAD_DATA, f"unexpected: {exc!r}"))

    def resolve_cusip(self, issuer_name: str) -> tuple[str, int] | None:
        """Derive the CUSIP from the data set by issuer name (not SEC-stated)."""
        with tempfile.TemporaryDirectory() as tmp:
            return find_cusip_by_issuer(self._dataset(Path(tmp)), issuer_name)
