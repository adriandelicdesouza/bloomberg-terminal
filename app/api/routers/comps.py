"""Comparable-company and precedent-transaction tables (issue #719).

Multiples come from ``erp_engine.multiples`` in Decimal. The browser only formats the
strings returned here. Peer fundamentals come from a lookup that reads no provider yet:
until the free data connectors (#720) supply them, every peer answers "Unavailable",
with the source named and no as-of date. A missing number is never shown as zero.
Precedent deals are entered by hand on each request and are not stored.
"""

from __future__ import annotations

import datetime as dt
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
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.db.models_ref import Instrument
from app.api.db.models_val import PeerSet
from app.api.deps import SessionDep, iso, not_found
from app.api.valuation.comps_bridge import QUARTILES, bridge, percentile
from app.api.valuation.peer_fundamentals import load_peer_inputs

router = APIRouter(prefix="/api/comps", tags=["valuation"])

NO_PROVIDER = "no peer fundamentals provider connected (free connectors, #720)"
MAX_PEERS = 50


class DealIn(BaseModel):
    target: str = Field(min_length=1, max_length=200)
    announced: str = Field(min_length=1, max_length=32)
    enterprise_value: str
    ltm_revenue: str | None = None
    ltm_ebitda: str | None = None
    source: str = Field(min_length=1, max_length=300)
    as_of: str = Field(min_length=1, max_length=32)


class PeersIn(BaseModel):
    peer_ids: list[int] = Field(max_length=MAX_PEERS)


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
    """Annual 10-K inputs and the latest close, read from the database (#719, PR 2)."""
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    return load_peer_inputs(session, inst).fundamentals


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


def saved_peer_ids(session: Session, instrument_id: int) -> list[int]:
    row = session.get(PeerSet, instrument_id)
    return [] if row is None else list(row.peer_ids)


def dcf_reference(session: Session, instrument_id: int) -> dict[str, Any]:
    """The erp_engine fair value and belief band, or unavailable with the reason."""
    from erp_engine.core.errors import EngineError

    from app.api.valuation.assumptions import Unavailable
    from app.api.valuation.service import get_bundle

    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    try:
        b = get_bundle(session, inst, dt.datetime.now(dt.UTC))
    except (Unavailable, EngineError) as exc:
        return {"status": "unavailable", "reason": str(exc)}
    q = Decimal("0.0001")
    return {
        "status": "ok",
        "fair_value": str(b.result.per_share.value.quantize(q)),
        "p10": None if b.belief is None else str(b.belief.p10.quantize(q)),
        "p90": None if b.belief is None else str(b.belief.p90.quantize(q)),
        "source": "erp_engine",
        "as_of": iso(b.run.run_ts),
    }


def _stats_for(values: list[Decimal]) -> dict[str, Any]:
    out = _stats(summarize(values))
    for key, q in QUARTILES:
        if key == "median":
            continue
        p = percentile(values, q)
        out[key] = None if p is None else str(p.quantize(Decimal("0.01")))
    return out


def _parse_peer_query(peers: str, instrument_id: int) -> list[int]:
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
    return peer_ids


@router.get("/{instrument_id}/peers")
def get_peers(instrument_id: int, session: SessionDep) -> dict[str, Any]:
    """The saved peer set for a subject. Empty when none was saved."""
    if session.get(Instrument, instrument_id) is None:
        raise not_found(f"instrument {instrument_id}")
    row = session.get(PeerSet, instrument_id)
    return {
        "instrument_id": instrument_id,
        "peer_ids": [] if row is None else list(row.peer_ids),
        "updated_at": None if row is None else iso(row.updated_at),
    }


@router.put("/{instrument_id}/peers")
def put_peers(instrument_id: int, body: PeersIn, session: SessionDep) -> dict[str, Any]:
    """Replace the saved peer set. Duplicates and the subject itself are dropped.

    Writes are guarded by the app-wide write guard (token, trusted LAN or Access).
    """
    if session.get(Instrument, instrument_id) is None:
        raise not_found(f"instrument {instrument_id}")
    ids: list[int] = []
    for pid in body.peer_ids:
        if pid != instrument_id and pid not in ids:
            ids.append(pid)
    known = set(
        session.scalars(select(Instrument.id).where(Instrument.id.in_(ids))).all()
    )
    unknown = [pid for pid in ids if pid not in known]
    if unknown:
        raise HTTPException(
            status_code=422, detail={"code": "unknown_peer", "ids": unknown}
        )
    row = session.get(PeerSet, instrument_id)
    now = dt.datetime.now(dt.UTC)
    if row is None:
        session.add(PeerSet(instrument_id=instrument_id, peer_ids=ids, updated_at=now))
    else:
        row.peer_ids = ids
        row.updated_at = now
    session.commit()
    return {"instrument_id": instrument_id, "peer_ids": ids, "updated_at": iso(now)}


@router.get("/{instrument_id}")
def comps_table(
    instrument_id: int, session: SessionDep, peers: str | None = None
) -> dict[str, Any]:
    """Subject, peers, summary statistics and the comps-vs-DCF bridge.

    ``peers`` (comma-separated instrument ids) overrides the saved set; without it the
    saved set for the subject is used.
    """
    subject = fundamentals_for(session, instrument_id)
    if peers is None:
        peer_ids = saved_peer_ids(session, instrument_id)
        peer_source = "saved"
    else:
        peer_ids = _parse_peer_query(peers, instrument_id)
        peer_source = "query"
    peer_ids = peer_ids[:MAX_PEERS]
    peer_rows = {}
    per_name: dict[str, list[Decimal]] = {name: [] for name in PEER_MULTIPLES}
    for pid in peer_ids:
        f = fundamentals_for(session, pid)
        peer_rows[str(pid)] = _row(f)
        for name, m in peer_multiples(f).items():
            if m.value is not None:
                per_name[name].append(m.value)
    return {
        "subject": {"instrument_id": instrument_id, **_row(subject)},
        "peers": peer_rows,
        "peer_ids": peer_ids,
        "peer_source": peer_source,
        "stats": {name: _stats_for(per_name[name]) for name in PEER_MULTIPLES},
        "peer_count": len(peer_ids),
        "bridge": bridge(subject, per_name, dcf_reference(session, instrument_id)),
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
