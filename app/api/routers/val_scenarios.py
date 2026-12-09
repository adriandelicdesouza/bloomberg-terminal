"""Saved DCF scenarios for one equity: named, versioned, append-only.

A scenario is saved from a what-if run: the engine inputs, the result and the engine
version. A new version is a new row; nothing is edited. An unavailable run is refused,
so a scenario never holds a value the engine did not produce.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from erp_engine.version import ENGINE_VERSION
from fastapi import APIRouter, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.db.models_ref import Instrument
from app.api.db.models_val import Scenario, ScenarioVersion
from app.api.deps import SessionDep, not_found
from app.api.routers.val import WhatIfBody, whatif

router = APIRouter(prefix="/api/val", tags=["valuation"])


class ScenarioIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    inputs: dict[str, str]


class VersionIn(BaseModel):
    inputs: dict[str, str]


def _run(
    session: SessionDep, instrument_id: int, inputs: dict[str, str]
) -> dict[str, Any]:
    """The engine's full run for these inputs. Refused when no fair value comes back."""
    result = whatif(instrument_id, WhatIfBody(mode="full", inputs=inputs), session)
    fair = result["fair_value"]
    if fair.get("status") != "ok":
        raise HTTPException(
            422,
            {"code": "not_saved", "detail": fair.get("reason") or "no fair value"},
        )
    return jsonable_encoder(
        {
            "wacc": result["wacc"],
            "fair_value": fair,
            "enterprise_value": result["enterprise_value"],
            "rows": result["rows"],
            "as_of": result["as_of"],
        }
    )


def _require_instrument(session: SessionDep, instrument_id: int) -> Instrument:
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    return inst


def _scenario(session: SessionDep, instrument_id: int, scenario_id: int) -> Scenario:
    row = session.get(Scenario, scenario_id)
    if row is None or row.instrument_id != instrument_id:
        raise not_found(f"scenario {scenario_id}")
    return row


def _version_json(v: ScenarioVersion) -> dict[str, Any]:
    return {
        "version": v.version,
        "inputs": v.inputs,
        "result": v.result,
        "engine_version": v.engine_version,
        "saved_at": v.saved_at.isoformat(),
    }


@router.post("/{instrument_id}/scenarios", status_code=201)
def create_scenario(instrument_id: int, body: ScenarioIn, session: SessionDep) -> dict:
    _require_instrument(session, instrument_id)
    result = _run(session, instrument_id, body.inputs)
    scenario = Scenario(instrument_id=instrument_id, name=body.name.strip())
    session.add(scenario)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            409, {"code": "name_taken", "detail": f"{body.name} already exists"}
        ) from None
    session.add(
        ScenarioVersion(
            scenario_id=scenario.id,
            version=1,
            inputs=body.inputs,
            result=result,
            engine_version=ENGINE_VERSION,
        )
    )
    session.commit()
    return {"id": scenario.id, "name": scenario.name, "version": 1}


@router.get("/{instrument_id}/scenarios")
def list_scenarios(instrument_id: int, session: SessionDep) -> dict:
    _require_instrument(session, instrument_id)
    scenarios = session.scalars(
        select(Scenario)
        .where(Scenario.instrument_id == instrument_id)
        .order_by(Scenario.name)
    ).all()
    rows = []
    for s in scenarios:
        latest = session.scalars(
            select(ScenarioVersion)
            .where(ScenarioVersion.scenario_id == s.id)
            .order_by(ScenarioVersion.version.desc())
            .limit(1)
        ).first()
        rows.append(
            {
                "id": s.id,
                "name": s.name,
                "latest_version": latest.version if latest else None,
                "fair_value": latest.result["fair_value"] if latest else None,
                "saved_at": latest.saved_at.isoformat() if latest else None,
            }
        )
    return {"rows": rows, "as_of": dt.datetime.now(dt.UTC).isoformat()}


@router.get("/{instrument_id}/scenarios/{scenario_id}")
def get_scenario(instrument_id: int, scenario_id: int, session: SessionDep) -> dict:
    _require_instrument(session, instrument_id)
    s = _scenario(session, instrument_id, scenario_id)
    versions = session.scalars(
        select(ScenarioVersion)
        .where(ScenarioVersion.scenario_id == s.id)
        .order_by(ScenarioVersion.version.desc())
    ).all()
    return {
        "id": s.id,
        "name": s.name,
        "versions": [_version_json(v) for v in versions],
    }


@router.post("/{instrument_id}/scenarios/{scenario_id}/versions", status_code=201)
def save_version(
    instrument_id: int, scenario_id: int, body: VersionIn, session: SessionDep
) -> dict:
    _require_instrument(session, instrument_id)
    _scenario(session, instrument_id, scenario_id)
    result = _run(session, instrument_id, body.inputs)
    next_version = (
        session.scalar(
            select(func.max(ScenarioVersion.version)).where(
                ScenarioVersion.scenario_id == scenario_id
            )
        )
        or 0
    ) + 1
    session.add(
        ScenarioVersion(
            scenario_id=scenario_id,
            version=next_version,
            inputs=body.inputs,
            result=result,
            engine_version=ENGINE_VERSION,
        )
    )
    session.commit()
    return {"id": scenario_id, "version": next_version}
