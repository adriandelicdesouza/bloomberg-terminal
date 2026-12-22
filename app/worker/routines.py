"""Saved routines (M4, #721): registered jobs run in order on a schedule.

A routine is declared in ``schedule.toml`` as ``[routines.NAME]`` with ``cron``,
optional ``description`` and ``daily``, and ``steps``: a non-empty list of names of
registered jobs. Steps are job names only, never shell commands. There is no AI runner
here and nothing is sent outbound.

Each routine becomes a job in REGISTRY. A run of the routine records one ``jobs.runs``
row, and each step records its own row through ``execute()`` with the same slot, so
its idempotency keys behave exactly like the scheduled jobs. Steps run in order; the
first failed step fails the routine, and the later steps do not run.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import psycopg

from app.worker.config import RoutineSpec, Schedule, conninfo
from app.worker.jobs import REGISTRY, Job, execute, slot_key

# Routine jobs registered by this module, so a rebuild replaces them and nothing else.
_ROUTINE_NAMES: set[str] = set()


def _make_fn(spec: RoutineSpec, steps: tuple[Job, ...]):
    def fn(params: Mapping[str, Any]) -> Mapping[str, int]:
        slot = params["slot"]
        done = 0
        with psycopg.connect(conninfo()) as conn:
            for step in steps:
                outcome = execute(conn, step, slot, {"routine": spec.name})
                if outcome.status == "failed":
                    raise RuntimeError(f"step {step.name} failed: {outcome.error}")
                done += 1
        return {"steps": len(steps), "completed": done}

    return fn


def validate_routines(schedule: Schedule) -> None:
    """Every step is a base job (not a routine), and no routine shadows a job."""
    base = {n: j for n, j in REGISTRY.items() if n not in _ROUTINE_NAMES}
    for spec in schedule.routines.values():
        if spec.name in base:
            raise ValueError(
                f"routine {spec.name!r} clashes with a job of the same name"
            )
        for step in spec.steps:
            if step in schedule.routines:
                raise ValueError(
                    f"routine {spec.name!r}: step {step!r} is a routine (no nesting)"
                )
            if step not in base:
                raise ValueError(f"routine {spec.name!r}: unknown job {step!r}")


def register_routines(schedule: Schedule) -> list[str]:
    """Register each routine in REGISTRY (replacing earlier routine registrations)."""
    validate_routines(schedule)
    for name in _ROUTINE_NAMES:
        REGISTRY.pop(name, None)
    _ROUTINE_NAMES.clear()
    for spec in schedule.routines.values():
        steps = tuple(REGISTRY[s] for s in spec.steps)
        REGISTRY[spec.name] = Job(spec.name, _make_fn(spec, steps), slot_key(spec.name))
        _ROUTINE_NAMES.add(spec.name)
    return sorted(_ROUTINE_NAMES)
