"""Valuation routes for the VAL and DCF pages (#207, M3).

Every answer is a Val. The engine (``erp_engine.run_valuation``) needs the company's
financial statements and forecast drivers. Those come from the SEC source, which is not
ingested yet, so each route says so rather than inventing numbers. The routes exist so
the pages show a clear reason instead of a 404.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.db.models_ref import Instrument
from app.api.deps import SessionDep, not_found
from app.api.val import Val, unavailable_val

router = APIRouter(prefix="/api/val", tags=["valuation"])

NO_STATEMENTS = (
    "no financial statements stored: the SEC source is not ingested yet, "
    "so the engine has no inputs (valuation needs erp_engine inputs)"
)


def _check(session, instrument_id: int) -> None:
    if session.get(Instrument, instrument_id) is None:
        raise not_found(f"instrument {instrument_id}")


@router.get("/{instrument_id}/latest", response_model=Val[dict])
def latest(instrument_id: int, session: SessionDep) -> dict:
    _check(session, instrument_id)
    return unavailable_val(NO_STATEMENTS)


@router.get("/{instrument_id}/belief", response_model=Val[dict])
def belief(instrument_id: int, session: SessionDep) -> dict:
    _check(session, instrument_id)
    return unavailable_val(NO_STATEMENTS)


@router.get("/{instrument_id}/audit", response_model=Val[dict])
def audit(instrument_id: int, session: SessionDep) -> dict:
    _check(session, instrument_id)
    return unavailable_val(NO_STATEMENTS)


@router.get("/{instrument_id}/signals", response_model=Val[dict])
def signals(instrument_id: int, session: SessionDep) -> dict:
    _check(session, instrument_id)
    return unavailable_val(NO_STATEMENTS)


@router.get("/{instrument_id}/whatif/defaults", response_model=Val[dict])
def whatif_defaults(instrument_id: int, session: SessionDep) -> dict:
    _check(session, instrument_id)
    return unavailable_val(NO_STATEMENTS)


@router.post("/{instrument_id}/whatif", response_model=Val[dict])
def whatif(instrument_id: int, session: SessionDep) -> dict:
    _check(session, instrument_id)
    return unavailable_val(NO_STATEMENTS)
