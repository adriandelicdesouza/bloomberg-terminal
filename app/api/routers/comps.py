"""Comparable-company and precedent-transaction tables (issue #719).

Multiples come from ``erp_engine.multiples`` in Decimal. The browser only formats the
strings returned here. Peer fundamentals come from a lookup that reads no provider yet:
until the free data connectors (#720) supply them, every peer answers "Unavailable",
with the source named and no as-of date. A missing number is never shown as zero.
Precedent deals are entered by hand on each request and are not stored.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from erp_engine.multiples import (
    PEER_MULTIPLES,
    Deal,
    Fundamentals,
    Multiple,
    peer_multiples,
    precedent_multiples,
    summarize,
)
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.db.models_ref import Instrument
from app.api.deps import SessionDep, not_found

router = APIRouter(prefix="/api/comps", tags=["valuation"])

NO_PROVIDER = "no peer fundamentals provider connected (free connectors, #720)"


class DealIn(BaseModel):
    target: str = Field(min_length=1, max_length=200)
    announced: str = Field(min_length=1, max_length=32)
    enterprise_value: str
    ltm_revenue: str | None = None
    ltm_ebitda: str | None = None
    source: str = Field(min_length=1, max_length=300)
    as_of: str = Field(min_length=1, max_length=32)


class PrecedentsIn(BaseModel):
    deals: list[DealIn] = Field(min_length=1, max_length=200)


def _dec(raw: str | None, field: str) -> Decimal | None:
    if raw is None or raw.strip() == "":
        return None
    try:
        value = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise HTTPException(
            status_code=422, detail={"code": "bad_decimal", "field": field}
        ) from None
    if not value.is_finite():
        raise HTTPException(
            status_code=422, detail={"code": "bad_decimal", "field": field}
        )
    return value


def _fmt(m: Multiple) -> dict[str, Any]:
    if m.value is None:
        return {"status": "unavailable", "reason": m.reason}
    return {"status": "ok", "value": str(m.value)}


def _stats(stats: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in stats.items():
        if key == "count":
            out[key] = val
        else:
            out[key] = None if val is None else str(val)
    return out


def fundamentals_for(session: Session, instrument_id: int) -> Fundamentals:
    """Inputs with their source. No provider is wired yet, so nothing is filled."""
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    return Fundamentals(
        ticker=inst.display_symbol,
        price=None,
        diluted_shares=None,
        total_debt=None,
        cash=None,
        ltm_revenue=None,
        ltm_ebitda=None,
        ltm_eps=None,
        source=NO_PROVIDER,
        as_of=None,
    )


def _row(f: Fundamentals) -> dict[str, Any]:
    mults = peer_multiples(f)
    any_ok = any(m.value is not None for m in mults.values())
    return {
        "ticker": f.ticker,
        "source": f.source,
        "as_of": f.as_of,
        "status": "ok" if any_ok else "unavailable",
        "multiples": {name: _fmt(mults[name]) for name in PEER_MULTIPLES},
    }


@router.get("/{instrument_id}")
def comps_table(
    instrument_id: int, session: SessionDep, peers: str = ""
) -> dict[str, Any]:
    """Subject and a user-chosen peer set (comma-separated instrument ids)."""
    subject = fundamentals_for(session, instrument_id)
    peer_ids: list[int] = []
    for part in [p for p in peers.split(",") if p.strip()]:
        try:
            pid = int(part)
        except ValueError:
            raise HTTPException(
                status_code=422, detail={"code": "bad_peer_id", "value": part}
            ) from None
        if pid != instrument_id and pid not in peer_ids:
            peer_ids.append(pid)
    peer_rows = {}
    per_name: dict[str, list[Decimal]] = {name: [] for name in PEER_MULTIPLES}
    for pid in peer_ids[:50]:
        f = fundamentals_for(session, pid)
        peer_rows[str(pid)] = _row(f)
        for name, m in peer_multiples(f).items():
            if m.value is not None:
                per_name[name].append(m.value)
    return {
        "subject": {"instrument_id": instrument_id, **_row(subject)},
        "peers": peer_rows,
        "stats": {name: _stats(summarize(per_name[name])) for name in PEER_MULTIPLES},
        "peer_count": len(peer_ids[:50]),
    }


@router.post("/precedents")
def precedent_table(body: PrecedentsIn) -> dict[str, Any]:
    """Manually entered precedent deals, with EV/LTM revenue and EV/LTM EBITDA."""
    names = ("EV/LTM revenue", "EV/LTM EBITDA")
    rows = []
    per_name: dict[str, list[Decimal]] = {name: [] for name in names}
    for d in body.deals:
        ev = _dec(d.enterprise_value, "enterprise_value")
        if ev is None:
            raise HTTPException(
                status_code=422, detail={"code": "missing_ev", "target": d.target}
            )
        deal = Deal(
            target=d.target,
            announced=d.announced,
            enterprise_value=ev,
            ltm_revenue=_dec(d.ltm_revenue, "ltm_revenue"),
            ltm_ebitda=_dec(d.ltm_ebitda, "ltm_ebitda"),
            source=d.source,
            as_of=d.as_of,
        )
        mults = precedent_multiples(deal)
        for name in names:
            if mults[name].value is not None:
                per_name[name].append(mults[name].value)
        rows.append(
            {
                "target": deal.target,
                "announced": deal.announced,
                "source": deal.source,
                "as_of": deal.as_of,
                "multiples": {name: _fmt(mults[name]) for name in names},
            }
        )
    return {
        "deals": rows,
        "stats": {name: _stats(summarize(per_name[name])) for name in names},
    }
