"""Build, run and store a valuation for one instrument.

``get_bundle`` derives the assumptions from stored sources, runs the engine, draws the
belief band and stores a ``val.runs`` row when the engine's input hash is new. The
previous stored run is the "prior run" on the VAL page.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from erp_engine.api import ValuationResult
from erp_engine.core.errors import EngineError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.cik import resolve_cik
from app.api.db.models_ref import Instrument
from app.api.db.models_val import BeliefRun, ValuationRun
from app.api.valuation import runner
from app.api.valuation.assumptions import Assumptions, Unavailable, derive
from app.api.valuation.history import (
    annual_history,
    reported_diluted_shares,
    shares_outstanding,
)
from app.api.valuation.market import load_market

D = Decimal
GEOMETRY_VERSION = "scenario-draws-1"  # independent draws; not the geometry belief


@dataclass
class Bundle:
    instrument: Instrument
    assumptions: Assumptions
    result: ValuationResult
    belief: runner.Belief | None
    run: ValuationRun
    prior: ValuationRun | None
    accessions: list[str]
    today: dt.date


def _stored_beta(run: ValuationRun | None) -> tuple[D | None, dt.datetime | None]:
    if run is None:
        return None, None
    raw = (run.inputs or {}).get("beta_raw")
    return (D(raw) if raw else None), run.run_ts


def _latest_runs(
    session: Session, instrument_id: int, n: int = 2
) -> list[ValuationRun]:
    return list(
        session.scalars(
            select(ValuationRun)
            .where(
                ValuationRun.instrument_id == instrument_id,
                ValuationRun.error.is_(None),
            )
            .order_by(ValuationRun.run_ts.desc(), ValuationRun.id.desc())
            .limit(n)
        )
    )


def _inputs_json(a: Assumptions, beta_raw: D | None, accessions: list[str]) -> dict:
    return {
        "beta_raw": None if beta_raw is None else str(beta_raw),
        "assumptions": {
            "growth": str(a.growth0),
            "ebit_margin": str(a.ebit_margin),
            "terminal_growth": str(a.terminal_g),
            "tax": str(a.tax),
            "da_pct": str(a.da_pct),
            "capex_pct": str(a.capex_pct),
            "nwc_pct": str(a.nwc_pct),
            "wacc": str(a.wacc),
            "ke": str(a.ke),
            "price": None if a.price is None else str(a.price),
        },
        "notes": [n.__dict__ for n in a.notes],
        "flags": list(a.flags),
        "accessions": accessions,
    }


def require_usable_fair_value(per_share) -> None:
    """A negative fair value per share is a model failure, not a price.

    For example, cash flows that cannot support the debt. It is shown as unavailable.
    """
    if per_share < 0:
        raise Unavailable(
            "the engine returned a negative fair value per share, which is not "
            "a usable estimate for these stored inputs"
        )


# Trigger values allowed by the val.runs check constraint.
TRIGGERS = ("nightly", "filing", "manual")


def get_bundle(
    session: Session,
    instrument: Instrument,
    now: dt.datetime,
    trigger: str = "manual",
) -> Bundle:
    """Raises :class:`Unavailable` with the reason when a run cannot be built.

    ``trigger`` records why a new run was written: ``nightly``, ``filing`` or
    ``manual``. It is stored only on a new run; an unchanged input hash reuses the
    stored run."""
    if trigger not in TRIGGERS:
        raise ValueError(f"trigger must be one of {TRIGGERS}, not {trigger!r}")
    if instrument.kind != "equity":
        raise Unavailable("valuation applies to equities only")
    if instrument.native_currency.strip() != "USD":
        raise Unavailable("valuation supports USD filers only for now")
    cik, problem = resolve_cik(session, instrument)
    if cik is None:
        raise Unavailable(problem or "no CIK available")
    years = annual_history(session, cik)
    shares = shares_outstanding(session, cik)
    existing = _latest_runs(session, instrument.id)
    beta_in = _stored_beta(existing[0] if existing else None)
    today = now.date()
    market = load_market(
        session, instrument.id, instrument.display_symbol, beta_in, now
    )
    a = derive(years, shares, market, today, reported_diluted_shares(session, cik))
    try:
        result = runner.run(a, today)
    except EngineError as exc:
        raise Unavailable(f"engine refused the inputs: {exc}") from exc
    require_usable_fair_value(result.per_share.value)
    accessions = sorted({i.accession for y in years for i in y.items.values()})
    run = existing[0] if existing else None
    if run is None or run.input_hash != result.input_hash:
        run = ValuationRun(
            instrument_id=instrument.id,
            engine_version=result.engine_version,
            module_versions=result.module_versions,
            input_hash=result.input_hash,
            output_hash=result.output_hash,
            inputs=_inputs_json(a, market.beta_raw, accessions),
            per_share=result.per_share.value,
            enterprise_value=result.primary.value,
            equity_value=result.equity_v.value,
            currency="USD",
            trigger=trigger,
        )
        session.add(run)
        session.flush()
        existing = [run, *existing]
    # The seed is kept with the stored belief run so a rerun shows the same band. Seeds
    # fit the column's 32-bit integer: 7 hex digits is below 2**28.
    stored_belief = session.scalar(
        select(BeliefRun).where(BeliefRun.valuation_run_id == run.id).limit(1)
    )
    seed = (
        stored_belief.seed
        if stored_belief is not None and stored_belief.seed is not None
        else int(result.input_hash[:7], 16)
    )
    belief = runner.belief(a, today, seed)
    if stored_belief is None and belief is not None:
        session.add(
            BeliefRun(
                instrument_id=instrument.id,
                geometry_version=GEOMETRY_VERSION,
                engine_version=result.engine_version,
                draws=belief.draws,
                seed=seed,
                percentiles={
                    "p10": str(belief.p10),
                    "p50": str(belief.p50),
                    "p90": str(belief.p90),
                },
                mean=belief.mean,
                sd=belief.sd,
                coverage_note="independent normal draws on growth, margin, WACC, "
                "terminal growth; not calibrated",
                valuation_run_id=run.id,
            )
        )
    session.commit()
    prior = existing[1] if len(existing) > 1 else None
    return Bundle(instrument, a, result, belief, run, prior, accessions, today)
