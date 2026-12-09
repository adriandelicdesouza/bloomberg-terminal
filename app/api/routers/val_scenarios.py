"""Saved DCF scenarios for one equity: named, versioned, append-only.

A scenario is saved from a what-if run: the engine inputs, the result and the engine
version. A new version is a new row; nothing is edited. An unavailable run is refused,
so a scenario never holds a value the engine did not produce.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from erp_engine.version import ENGINE_VERSION
from fastapi import APIRouter, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.cik import resolve_cik
from app.api.db.models_ref import Instrument
from app.api.db.models_val import Scenario, ScenarioVersion
from app.api.deps import SessionDep, not_found
from app.api.routers.val import MILLION, WhatIfBody, whatif
from app.api.val import ok_val, unavailable_val
from app.api.valuation.assumptions import FORECAST_YEARS
from app.api.valuation.history import annual_history
from app.api.valuation.stats import band

router = APIRouter(prefix="/api/val", tags=["valuation"])


class ScenarioIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    inputs: dict[str, str]
    paths: dict[str, list[str]] | None = None


class VersionIn(BaseModel):
    inputs: dict[str, str]
    paths: dict[str, list[str]] | None = None


def _flatten(
    inputs: dict[str, str], paths: dict[str, list[str]] | None
) -> dict[str, str]:
    """Stored form: one flat string map. A yearly path value is keyed "growth[2]"."""
    flat = dict(inputs)
    for key, values in (paths or {}).items():
        for i, value in enumerate(values):
            flat[f"{key}[{i}]"] = value
    return flat


def _unflatten(flat: dict[str, str]) -> tuple[dict[str, str], dict[str, list[str]]]:
    inputs: dict[str, str] = {}
    by_name: dict[str, dict[int, str]] = {}
    for key, value in flat.items():
        if key.endswith("]") and "[" in key:
            name, index = key[:-1].split("[", 1)
            by_name.setdefault(name, {})[int(index)] = value
        else:
            inputs[key] = value
    paths = {name: [years[i] for i in sorted(years)] for name, years in by_name.items()}
    return inputs, paths


def _run(
    session: SessionDep, instrument_id: int, flat: dict[str, str]
) -> dict[str, Any]:
    """The engine's full run for these inputs. Refused when no fair value comes back."""
    inputs, paths = _unflatten(flat)
    result = whatif(
        instrument_id,
        WhatIfBody(mode="full", inputs=inputs, paths=paths or None),
        session,
    )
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
    flat = _flatten(body.inputs, body.paths)
    result = _run(session, instrument_id, flat)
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
            inputs=flat,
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
    flat = _flatten(body.inputs, body.paths)
    result = _run(session, instrument_id, flat)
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
            inputs=flat,
            result=result,
            engine_version=ENGINE_VERSION,
        )
    )
    session.commit()
    return {"id": scenario_id, "version": next_version}


DRIVERS = (
    ("growth", "Revenue growth (year on year)"),
    ("ebit_margin", "Operating margin"),
    ("da_pct", "D&A % of revenue"),
    ("capex_pct", "Capex % of revenue"),
)


def _band(points: list[dict[str, Any]]) -> dict[str, Any]:
    """Band of the historical driver values (percent units); None values are skipped."""
    return band([Decimal(p["value"]) for p in points if p["value"] is not None])


def _years_after(day: dt.date, years: int) -> str:
    return day.replace(year=day.year + years).isoformat()


def _ratio(num: Decimal | None, den: Decimal | None) -> Decimal | None:
    if num is None or den is None or den == 0:
        return None
    return num / den


@router.get("/{instrument_id}/drivers/history")
def driver_history(instrument_id: int, session: SessionDep) -> dict:
    """Each what-if driver as a yearly ratio from the filings (percent), oldest first.

    The engine uses trailing averages and CAGRs of these ratios; the chart shows each
    year so the driver can be judged against its history. A year the filings do not
    report is null, never filled in.
    """
    inst = _require_instrument(session, instrument_id)
    cik, problem = resolve_cik(session, inst)
    if cik is None:
        return unavailable_val(problem or "no CIK available")
    years = sorted(annual_history(session, cik, max_years=11), key=lambda y: y.end)
    series: dict[str, list[dict[str, Any]]] = {key: [] for key, _ in DRIVERS}
    prev_revenue: Decimal | None = None
    for y in years:
        revenue = y.get("revenue")
        capex = y.get("capex")
        values = {
            "growth": None
            if prev_revenue is None or revenue is None
            else _ratio(revenue, prev_revenue),
            "ebit_margin": _ratio(y.get("ebit"), revenue),
            "da_pct": _ratio(y.get("da"), revenue),
            "capex_pct": _ratio(None if capex is None else abs(capex), revenue),
        }
        if values["growth"] is not None:
            values["growth"] = values["growth"] - 1
        for key, _label in DRIVERS:
            v = values[key]
            # Percent units, so the browser formats without scaling.
            pct_text = None if v is None else str((v * 100).quantize(Decimal("0.01")))
            series[key].append(
                {
                    "year": y.end.isoformat(),
                    "value": pct_text,
                }
            )
        prev_revenue = revenue
    as_of = dt.datetime.now(dt.UTC).isoformat()
    band = {key: _band(series[key]) for key, _label in DRIVERS}
    return ok_val(
        {
            "drivers": [
                {"key": key, "label": label, "points": series[key], "band": band[key]}
                for key, label in DRIVERS
            ],
            "as_of": as_of,
        },
        "SEC companyfacts",
        as_of,
    )


class ProjectionIn(BaseModel):
    paths: dict[str, list[str]]


@router.post("/{instrument_id}/projection")
def projection(instrument_id: int, body: ProjectionIn, session: SessionDep) -> dict:
    """Forecast statement lines implied by the yearly drivers, in USD millions.

    Revenue grows from the last reported year by the growth path. EBIT, D&A
    and capex are that revenue times their margin or percentage path. A missing
    last revenue is unavailable rather than guessed.
    """
    inst = _require_instrument(session, instrument_id)
    cik, problem = resolve_cik(session, inst)
    if cik is None:
        return unavailable_val(problem or "no CIK available")
    years = sorted(annual_history(session, cik, max_years=11), key=lambda y: y.end)
    last = years[-1] if years else None
    last_revenue = last.get("revenue") if last else None
    if last is None or last_revenue is None:
        return unavailable_val("no reported revenue to project from")
    paths = {key: [Decimal(v) for v in values] for key, values in body.paths.items()}
    for key in ("growth", "ebit_margin", "da_pct", "capex_pct"):
        if key not in paths or len(paths[key]) != FORECAST_YEARS:
            return unavailable_val(f"{key} path needs {FORECAST_YEARS} yearly values")
    lines: dict[str, list[dict[str, Any]]] = {
        "revenue": [],
        "ebit": [],
        "da": [],
        "capex": [],
    }
    revenue = last_revenue
    as_of = dt.datetime.now(dt.UTC).isoformat()
    for i in range(FORECAST_YEARS):
        revenue = revenue * (1 + paths["growth"][i])
        values = {
            "revenue": revenue,
            "ebit": revenue * paths["ebit_margin"][i],
            "da": revenue * paths["da_pct"][i],
            "capex": revenue * paths["capex_pct"][i],
        }
        year = _years_after(last.end, i + 1)
        for key, v in values.items():
            lines[key].append(
                {"year": year, "value": str((v / MILLION).quantize(Decimal("0.1")))}
            )
    return ok_val(
        {"lines": lines, "unit": "USD m", "as_of": as_of}, "erp_engine drivers", as_of
    )
