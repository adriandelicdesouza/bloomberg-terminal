"""Filing-over-filing XBRL restatement detector (#748).

Compares dimensionless ``source.reported_facts`` across sequential periodic
filings (10-K, 10-K/A, 10-Q, 10-Q/A) of one CIK. Facts are matched by
(taxonomy, tag, unit, period_start, period_end); within a key the values are
ordered by filing date ascending and each filing is compared with the one before
it. Money maths is Decimal and exact; the browser only formats.

A revision is *material* when the absolute change exceeds 1% of the prior value
(compared as ``|delta| > |prior| * 0.01``, with no rounding) or the sign flips.
A zero prior with a non-zero new value has no percentage and counts as material.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.db.models_source import Filing, ReportedFact
from app.api.deps import iso

PERIODIC_FORMS = frozenset({"10-K", "10-K/A", "10-Q", "10-Q/A"})
MATERIAL_PCT = Decimal("0.01")
SOURCE = "SEC companyfacts"
_PCT_PLACES = Decimal("0.0001")

Key = tuple[str, str, str, dt.date | None, dt.date]


@dataclass(frozen=True)
class Restatement:
    taxonomy: str
    bare_tag: str
    unit: str
    period_start: dt.date | None
    period_end: dt.date
    prior_value: Decimal
    new_value: Decimal
    delta: Decimal
    pct_change: Decimal | None  # percent points; None when the prior value is zero
    sign_flip: bool
    material: bool
    prior_accession: str
    prior_form: str
    prior_filed_date: dt.date
    prior_url: str
    new_accession: str
    new_form: str
    new_filed_date: dt.date
    new_url: str
    retrieved_at: dt.datetime | None

    @property
    def kind(self) -> str:
        """instant, annual, quarterly or other, by the duration of the period."""
        if self.period_start is None:
            return "instant"
        days = (self.period_end - self.period_start).days
        if 350 <= days <= 380:
            return "annual"
        return "quarterly" if 80 <= days <= 100 else "other"

    @property
    def tag(self) -> str:
        return f"{self.taxonomy}:{self.bare_tag}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "tag": self.tag,
            "unit": self.unit,
            "period_start": self.period_start.isoformat()
            if self.period_start
            else None,
            "period_end": self.period_end.isoformat(),
            "prior_value": format(self.prior_value, "f"),
            "new_value": format(self.new_value, "f"),
            "delta": format(self.delta, "f"),
            "pct_change": None
            if self.pct_change is None
            else format(self.pct_change, "f"),
            "sign_flip": self.sign_flip,
            "material": self.material,
            "prior": {
                "accession": self.prior_accession,
                "form": self.prior_form,
                "filed_date": self.prior_filed_date.isoformat(),
                "url": self.prior_url,
            },
            "new": {
                "accession": self.new_accession,
                "form": self.new_form,
                "filed_date": self.new_filed_date.isoformat(),
                "url": self.new_url,
            },
            "source": SOURCE,
            "as_of": iso(self.retrieved_at) if self.retrieved_at else "",
        }

    def cell_dict(self) -> dict[str, Any]:
        """The compact form attached to a restated statement cell."""
        d = self.as_dict()
        return {
            k: d[k]
            for k in (
                "prior_value",
                "new_value",
                "delta",
                "pct_change",
                "sign_flip",
                "material",
                "prior",
                "new",
            )
        }


def _pct(delta: Decimal, prior: Decimal) -> Decimal | None:
    if prior == 0:
        return None
    with localcontext() as ctx:
        ctx.prec = 50
        return (delta / abs(prior) * 100).quantize(_PCT_PLACES)


def compare(prior: Decimal, new: Decimal) -> tuple[Decimal, Decimal | None, bool, bool]:
    """(delta, pct_change, sign_flip, material) for one prior -> new revision."""
    delta = new - prior
    if delta == 0:
        return delta, None if prior == 0 else Decimal(0), False, False
    flip = (prior < 0 < new) or (new < 0 < prior)
    material = flip or prior == 0 or abs(delta) > abs(prior) * MATERIAL_PCT
    return delta, _pct(delta, prior), flip, material


def detect(rows: Iterable[tuple[ReportedFact, Filing]]) -> list[Restatement]:
    """Revisions between consecutive filings that report the same fact key."""
    groups: dict[Key, list[tuple[ReportedFact, Filing]]] = {}
    for fact, filing in rows:
        if fact.dimension is not None or filing.form not in PERIODIC_FORMS:
            continue
        key = (fact.taxonomy, fact.tag, fact.unit, fact.period_start, fact.period_end)
        groups.setdefault(key, []).append((fact, filing))
    out: list[Restatement] = []
    for key, items in groups.items():
        items.sort(key=lambda p: (p[1].filed_date, p[1].accession, p[0].id or 0))
        # One value per accession (the last row wins), kept in filing order.
        by_acc: dict[str, tuple[ReportedFact, Filing]] = {}
        for pair in items:
            by_acc.pop(pair[1].accession, None)
            by_acc[pair[1].accession] = pair
        seq = list(by_acc.values())
        for (pf, pfil), (nf, nfil) in zip(seq, seq[1:], strict=False):
            delta, pct, flip, material = compare(pf.value, nf.value)
            if delta == 0:
                continue
            out.append(
                Restatement(
                    taxonomy=key[0],
                    bare_tag=key[1],
                    unit=key[2],
                    period_start=key[3],
                    period_end=key[4],
                    prior_value=pf.value,
                    new_value=nf.value,
                    delta=delta,
                    pct_change=pct,
                    sign_flip=flip,
                    material=material,
                    prior_accession=pfil.accession,
                    prior_form=pfil.form,
                    prior_filed_date=pfil.filed_date,
                    prior_url=pfil.url,
                    new_accession=nfil.accession,
                    new_form=nfil.form,
                    new_filed_date=nfil.filed_date,
                    new_url=nfil.url,
                    retrieved_at=nf.retrieved_at,
                )
            )
    out.sort(key=lambda r: (r.period_end, r.tag, r.new_filed_date), reverse=True)
    return out


def load(session: Session, cik: str) -> list[Restatement]:
    rows = session.execute(
        select(ReportedFact, Filing)
        .join(Filing, Filing.id == ReportedFact.filing_id)
        .where(
            Filing.cik == cik,
            Filing.form.in_(PERIODIC_FORMS),
            ReportedFact.dimension.is_(None),
        )
    ).all()
    return detect((f, fl) for f, fl in rows)


def has_sec_facts(session: Session, cik: str) -> bool:
    return (
        session.scalar(
            select(ReportedFact.id)
            .join(Filing, Filing.id == ReportedFact.filing_id)
            .where(Filing.cik == cik, ReportedFact.dimension.is_(None))
            .limit(1)
        )
        is not None
    )


def index_for_cells(
    restatements: Iterable[Restatement],
) -> dict[tuple[str, dt.date, str, str], Restatement]:
    """Revision by (bare tag, period_end, kind, new accession) for statement cells.

    A cell shows the latest-filed value, so it matches the revision whose new
    accession is the cell's accession. Material revisions win a tie.
    """
    out: dict[tuple[str, dt.date, str, str], Restatement] = {}
    for r in sorted(restatements, key=lambda r: (r.material, r.prior_filed_date)):
        out[(r.bare_tag, r.period_end, r.kind, r.new_accession)] = r
    return out
