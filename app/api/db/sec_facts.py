"""Pure SQLAlchemy queries for stored SEC ``source.reported_facts`` (#780).

Shared by the SEC FastAPI routes and ``app.api.valuation.history`` (used by the
worker's ``revalue_rescore`` job), keeping the worker free of FastAPI/Pydantic.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.db.models_source import Filing, ReportedFact


def facts(session: Session, cik: str, tag: str) -> list[tuple[ReportedFact, Filing]]:
    """Dimensionless facts for one tag, newest period first, then newest filing."""
    rows = session.execute(
        select(ReportedFact, Filing)
        .join(Filing, Filing.id == ReportedFact.filing_id)
        .where(
            Filing.cik == cik,
            ReportedFact.tag == tag,
            ReportedFact.dimension.is_(None),
        )
        .order_by(
            ReportedFact.period_end.desc(),
            Filing.filed_date.desc(),
            ReportedFact.id.desc(),
        )
    ).all()
    return [(f, fl) for f, fl in rows]


def latest_by_period(
    session: Session,
    cik: str,
    tag: str,
    want: Literal["annual", "quarterly", "instant"],
) -> dict[dt.date, tuple[ReportedFact, Filing]]:
    """Latest-filed value per period end for one tag and kind (latest-reported)."""
    out: dict[dt.date, tuple[ReportedFact, Filing]] = {}
    for fact, filing in facts(session, cik, tag):
        if want == "instant":
            if fact.period_start is not None:
                continue
        else:
            if fact.period_start is None:
                continue
            days = (fact.period_end - fact.period_start).days
            if want == "annual" and not 350 <= days <= 380:
                continue
            if want == "quarterly" and not 80 <= days <= 100:
                continue
        out.setdefault(fact.period_end, (fact, filing))
    return out
