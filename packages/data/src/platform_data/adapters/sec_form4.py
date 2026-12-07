"""SEC Form 4 insider transactions (issue #85; D7, D7a, D7c).

Terms: the same SEC EDGAR terms as :mod:`platform_data.adapters.sec` (checked
2026-12-06; 10 req/s fair-access cap, declared User-Agent, public reuse). Form 4
filings are listed in the issuer's submissions; each filing's XML
(``ownershipDocument``) is read from
``https://www.sec.gov/Archives/edgar/data/{issuer_cik}/{accession}/{document}``.
The listed primary document is the XSL-rendered path (``xslF345X05/x.xml``); the raw
XML is the same file name without the ``xsl…/`` prefix.

Only non-derivative transactions (``nonDerivativeTable``) are returned; derivative
rows (options, RSUs) are skipped and counted in the payload meta. Values are Decimal.
A transaction without a price (gifts, grants) keeps ``price=None`` with the
``missing`` flag. Footnoted values keep their number; the footnote is not parsed.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from platform_data.adapters.sec import (
    ARCHIVE_BASE,
    SecProvider,
    _error,
    parse_submissions,
)
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err, Ok, Result

TERMS_CHECKED = date(2026, 12, 6)
FORMS = ("4", "4/A")


@dataclass(frozen=True)
class InsiderTxRow:
    accession: str
    line: int
    filer_cik: str
    filer_name: str | None
    issuer_cik: str
    tx_date: date
    code: str
    shares: Decimal
    price: Decimal | None
    acquired_disposed: str | None
    owned_after: Decimal | None


def _text(node: ET.Element | None, path: str) -> str | None:
    if node is None:
        return None
    found = node.find(path)
    if found is None or found.text is None:
        return None
    return found.text.strip() or None


def _dec(raw: str | None, what: str) -> Decimal | None:
    if raw is None:
        return None
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise _error(ErrorKind.BAD_DATA, f"bad {what} {raw!r}") from exc


def raw_document(primary: str) -> str:
    """``xslF345X05/wk-form4.xml`` -> ``wk-form4.xml``."""
    return (
        primary.split("/", 1)[1]
        if primary.startswith("xsl") and "/" in primary
        else primary
    )


def parse_form4(body: bytes, accession: str) -> tuple[list[InsiderTxRow], int]:
    """Non-derivative rows and the number of derivative rows skipped."""
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise _error(ErrorKind.BAD_DATA, "unexpected DTD in Form 4")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise _error(ErrorKind.BAD_DATA, f"invalid XML: {exc}") from exc
    if root.tag != "ownershipDocument":
        raise _error(ErrorKind.BAD_DATA, f"not a Form 4 ownershipDocument: {root.tag}")
    issuer_cik = _text(root, "issuer/issuerCik")
    owner = root.find("reportingOwner/reportingOwnerId")
    filer_cik = _text(owner, "rptOwnerCik")
    if not issuer_cik or not filer_cik:
        raise _error(ErrorKind.BAD_DATA, "issuer or reporting owner CIK missing")
    rows: list[InsiderTxRow] = []
    for i, tx in enumerate(
        root.iterfind("nonDerivativeTable/nonDerivativeTransaction"), 1
    ):
        raw_date = _text(tx, "transactionDate/value")
        code = _text(tx, "transactionCoding/transactionCode")
        shares = _dec(_text(tx, "transactionAmounts/transactionShares/value"), "shares")
        if raw_date is None or code is None or shares is None:
            raise _error(
                ErrorKind.BAD_DATA, f"incomplete transaction {i} in {accession}"
            )
        try:
            tx_date = date.fromisoformat(raw_date[:10])
        except ValueError as exc:
            raise _error(ErrorKind.BAD_DATA, f"bad date {raw_date!r}") from exc
        rows.append(
            InsiderTxRow(
                accession=accession,
                line=i,
                filer_cik=filer_cik.zfill(10),
                filer_name=_text(owner, "rptOwnerName"),
                issuer_cik=issuer_cik.zfill(10),
                tx_date=tx_date,
                code=code,
                shares=shares,
                price=_dec(
                    _text(tx, "transactionAmounts/transactionPricePerShare/value"),
                    "price",
                ),
                acquired_disposed=_text(
                    tx, "transactionAmounts/transactionAcquiredDisposedCode/value"
                ),
                owned_after=_dec(
                    _text(
                        tx,
                        "postTransactionAmounts/sharesOwnedFollowingTransaction/value",
                    ),
                    "owned_after",
                ),
            )
        )
    skipped = len(root.findall("derivativeTable/derivativeTransaction"))
    return rows, skipped


class Form4Source:
    """OwnershipSource.insider_tx over an issuer's recent Form 4 filings."""

    def __init__(self, sec: SecProvider, *, max_filings: int = 40) -> None:
        self._sec = sec
        self._max = max_filings

    def rows(self, issuer_cik: str) -> list[InsiderTxRow]:
        """Transactions from the issuer's most recent Form 4 filings (newest first)."""
        if not issuer_cik.isdigit() or len(issuer_cik) > 10:
            raise _error(ErrorKind.NOT_FOUND, f"invalid CIK {issuer_cik!r}")
        sub = parse_submissions(
            self._sec._get(f"/submissions/CIK{int(issuer_cik):010d}.json")
        )
        filings = [f for f in sub.filings if f.form in FORMS and f.primary_document]
        out: list[InsiderTxRow] = []
        for f in filings[: self._max]:
            doc = raw_document(f.primary_document or "")
            url = f"{ARCHIVE_BASE}/{sub.cik}/{f.accession.replace('-', '')}/{doc}"
            out.extend(parse_form4(self._sec._get(url), f.accession)[0])
        return out

    def insider_tx(
        self, instrument: str
    ) -> Result[Sequence[Observation], ProviderError]:
        """`instrument` is the issuer CIK; one Observation (shares) per transaction."""
        retrieved = self._sec._clock()
        try:
            rows = self.rows(instrument)
        except ProviderError as exc:
            return Err(exc)
        return Ok(
            [
                Observation(
                    source="sec_edgar",
                    series=f"form4:{r.issuer_cik}:{r.accession}:{r.line}:{r.code}",
                    as_of=r.tx_date,
                    value=r.shares,
                    retrieved_at=retrieved,
                    flags=frozenset()
                    if r.price is not None
                    else frozenset({"missing"}),
                )
                for r in rows
            ]
        )
