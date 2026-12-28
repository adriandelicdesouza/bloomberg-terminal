"""Scheduler and job history read routes (JOBS page, #137).

Job definitions and run history come from ``jobs.definitions`` and ``jobs.runs``.
Feature flags are read from the server environment and shown read-only. The
worker heartbeat is not stored, so worker status is unavailable, not guessed.
"""

from __future__ import annotations

import datetime as dt
import os
from zoneinfo import ZoneInfo

from croniter import croniter
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.api.db.models_ops import DataQuality, JobDefinition, JobRun
from app.api.db.models_ref import Instrument
from app.api.db.models_source import Provider, ProviderFetch
from app.api.deps import SessionDep, iso, not_found

router = APIRouter(prefix="/api/jobs", tags=["jobs"])

FLAG_NAMES = (
    "NOTIFY_OUTBOUND_ENABLED",
    "AI_RUNNER_ENABLED",
    "AI_API_ADAPTER_ENABLED",
    "BOND_CREDIT_SPREAD_ENABLED",
)
_ON = {"1", "true", "yes", "on"}
# The worker runs the "heartbeat" job every 15 minutes; each run is a JobRun row.
# A heartbeat older than this many minutes means the worker is stale.
HEARTBEAT_STALE_MIN = 30
WORKER_NO_HEARTBEAT = "no heartbeat recorded; worker status unavailable"


class WorkerOut(BaseModel):
    status: str | None = None
    since: str | None = None
    reason: str | None = None


class JobRowOut(BaseModel):
    name: str
    label: str
    schedule: str
    enabled: bool
    last_run_at: str | None
    last_result: str
    next_run_at: str | None = None


class JobsBody(BaseModel):
    worker: WorkerOut
    rows: list[JobRowOut]


class RunRowOut(BaseModel):
    started_at: str
    duration_s: float | None
    status: str
    counts: dict
    error: str | None


class RunsBody(BaseModel):
    rows: list[RunRowOut]


class ProviderRowOut(BaseModel):
    provider: str
    status: str
    last_ok_at: str | None
    terms_checked: str | None
    rate_limit: str


class ProvidersBody(BaseModel):
    rows: list[ProviderRowOut]


class FlagRowOut(BaseModel):
    name: str
    on: bool


class FlagsBody(BaseModel):
    rows: list[FlagRowOut]


class DqRowOut(BaseModel):
    flag: str
    count: int
    oldest: str | None
    example_link: str | None


class DqBody(BaseModel):
    rows: list[DqRowOut]


class DqItemOut(BaseModel):
    instrument_id: int | None
    symbol: str | None
    reason: str | None
    flagged_at: str
    last_success_at: str | None
    link: str | None


class DqItemsBody(BaseModel):
    flag: str
    rows: list[DqItemOut]


class TriggerIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    slot: dt.datetime | None = None
    from_: dt.datetime | None = Field(default=None, alias="from")
    to: dt.datetime | None = None


class TriggerOut(BaseModel):
    job: str
    enqueued: int
    slots: list[str]


MAX_WINDOW = dt.timedelta(days=31)
MAX_SLOTS = 1000


def get_queue_app():
    """Procrastinate app used only to defer tasks (the worker defines the tasks)."""
    import procrastinate

    from app.worker.config import conninfo

    return procrastinate.App(
        connector=procrastinate.PsycopgConnector(conninfo=conninfo(search_path="jobs"))
    )


def _bad(msg: str) -> HTTPException:
    return HTTPException(status_code=422, detail={"code": "bad_request", "detail": msg})


def _aware(t: dt.datetime) -> dt.datetime:
    return t if t.tzinfo else t.replace(tzinfo=SCHEDULE_TZ)


def _slots(body: TriggerIn, cron: str) -> list[dt.datetime]:
    if body.slot is not None:
        if body.from_ or body.to:
            raise _bad("give either slot or from/to, not both")
        return [_aware(body.slot).astimezone(SCHEDULE_TZ)]
    if body.from_ is None or body.to is None:
        raise _bad("give slot, or both from and to")
    lo, hi = _aware(body.from_), _aware(body.to)
    if hi < lo:
        raise _bad("to is before from")
    if hi - lo > MAX_WINDOW:
        raise _bad("window is longer than 31 days")
    itr = croniter(cron, lo.astimezone(SCHEDULE_TZ) - dt.timedelta(seconds=1))
    out: list[dt.datetime] = []
    while True:
        nxt = itr.get_next(dt.datetime)
        if nxt > hi:
            break
        out.append(nxt)
        if len(out) > MAX_SLOTS:
            raise _bad("window holds too many slots")
    if not out:
        raise _bad("no scheduled slot in the window")
    return out


def _result_text(run: JobRun | None) -> str:
    if run is None:
        return "NEVER RUN"
    word = {"succeeded": "OK", "failed": "FAILED", "skipped": "SKIPPED"}.get(
        run.status, run.status.upper()
    )
    return f"{word}: {run.error}" if run.error else word


def _worker_status(session: SessionDep) -> dict:
    """Worker status from the latest heartbeat run (#137); no run is unavailable."""
    beat = session.scalar(
        select(JobRun)
        .where(JobRun.definition == "heartbeat")
        .order_by(JobRun.started_at.desc(), JobRun.id.desc())
        .limit(1)
    )
    if beat is None:
        return {"status": None, "since": None, "reason": WORKER_NO_HEARTBEAT}
    since = iso(beat.started_at)
    if beat.status != "succeeded":
        return {
            "status": "failing",
            "since": since,
            "reason": f"last heartbeat {beat.status}",
        }
    age = dt.datetime.now(dt.UTC) - beat.started_at
    if age > dt.timedelta(minutes=HEARTBEAT_STALE_MIN):
        mins = int(age.total_seconds() // 60)
        return {
            "status": "stale",
            "since": since,
            "reason": f"last heartbeat {mins} min ago",
        }
    return {"status": "ok", "since": since, "reason": None}


SCHEDULE_TZ = ZoneInfo("America/Toronto")  # the worker schedule's zone (schedule.toml)


def _next_run(cron: str, now: dt.datetime) -> str | None:
    """Next slot after ``now`` in the schedule zone; None for a bad cron."""
    try:
        nxt = croniter(cron, now.astimezone(SCHEDULE_TZ)).get_next(dt.datetime)
    except (ValueError, KeyError):
        return None
    return nxt.isoformat()


@router.get("", response_model=JobsBody)
def jobs(session: SessionDep) -> dict:
    defs = session.scalars(select(JobDefinition).order_by(JobDefinition.name)).all()
    now = dt.datetime.now(dt.UTC)
    rows = []
    for d in defs:
        last = session.scalar(
            select(JobRun)
            .where(JobRun.definition == d.name)
            .order_by(JobRun.started_at.desc(), JobRun.id.desc())
            .limit(1)
        )
        rows.append(
            {
                "name": d.name,
                "label": d.description or d.name,
                "schedule": d.schedule,
                "enabled": d.enabled,
                "last_run_at": iso(last.started_at) if last else None,
                "last_result": _result_text(last),
                "next_run_at": _next_run(d.schedule, now),
            }
        )
    return {"worker": _worker_status(session), "rows": rows}


@router.get("/providers", response_model=ProvidersBody)
def providers(session: SessionDep) -> dict:
    rows = []
    for p in session.scalars(select(Provider).order_by(Provider.code)).all():
        last_ok = session.scalar(
            select(func.max(ProviderFetch.retrieved_at)).where(
                ProviderFetch.provider_code == p.code,
                ProviderFetch.error.is_(None),
            )
        )
        rows.append(
            {
                "provider": p.name,
                "status": "enabled" if p.enabled else "disabled",
                "last_ok_at": iso(last_ok),
                "terms_checked": iso(p.terms_checked_at),
                "rate_limit": (
                    f"{p.rate_limit_per_second}/s"
                    if p.rate_limit_per_second is not None
                    else "not recorded"
                ),
            }
        )
    return {"rows": rows}


@router.get("/flags", response_model=FlagsBody)
def flags() -> dict:
    # Read-only view of the server env. The values change only in the env file.
    return {
        "rows": [
            {"name": n, "on": os.environ.get(n, "0").strip().lower() in _ON}
            for n in FLAG_NAMES
        ]
    }


@router.get("/dq", response_model=DqBody)
def data_quality(session: SessionDep) -> dict:
    rows = session.execute(
        select(
            DataQuality.flag,
            func.count(DataQuality.id),
            func.min(DataQuality.created_at),
        )
        .group_by(DataQuality.flag)
        .order_by(DataQuality.flag)
    ).all()
    return {
        "rows": [
            {
                "flag": flag,
                "count": int(count),
                "oldest": iso(oldest),
                "example_link": None,
            }
            for flag, count, oldest in rows
        ]
    }


@router.get("/dq/{flag}", response_model=DqItemsBody)
def data_quality_items(
    session: SessionDep, flag: str, limit: int = Query(200, ge=1, le=1000)
) -> dict:
    """Flagged items for one flag, each with its job's last successful run."""
    found = session.execute(
        select(DataQuality, Instrument.display_symbol, JobRun.definition)
        .outerjoin(Instrument, Instrument.id == DataQuality.instrument_id)
        .outerjoin(JobRun, JobRun.id == DataQuality.run_id)
        .where(DataQuality.flag == flag)
        .order_by(DataQuality.created_at.desc(), DataQuality.id.desc())
        .limit(limit)
    ).all()
    if not found:
        raise not_found(f"data-quality flag {flag}")
    last_ok: dict[str, dt.datetime | None] = {}
    rows = []
    for dq, symbol, definition in found:
        if definition is not None and definition not in last_ok:
            last_ok[definition] = session.scalar(
                select(func.max(JobRun.finished_at)).where(
                    JobRun.definition == definition, JobRun.status == "succeeded"
                )
            )
        rows.append(
            {
                "instrument_id": dq.instrument_id,
                "symbol": symbol,
                "reason": dq.detail,
                "flagged_at": iso(dq.created_at),
                "last_success_at": iso(last_ok.get(definition)) if definition else None,
                "link": f"{symbol} DES" if symbol else None,
            }
        )
    return {"flag": flag, "rows": rows}


@router.post("/{name}/trigger", response_model=TriggerOut)
def trigger(session: SessionDep, name: str, body: TriggerIn) -> dict:
    """Enqueue one slot or a bounded window of a registered job.

    Write-gated by the API auth middleware (POST under /api/). The worker's
    ``execute`` keys each run by slot, so a slot that already ran is skipped.
    Rate limits and terms errors are handled inside the job, unchanged.
    """
    from app.worker.jobs import REGISTRY
    from app.worker.queue import QUEUE, task_name

    d = session.get(JobDefinition, name)
    if d is None or name not in REGISTRY:
        raise not_found(f"job {name}")
    slots = _slots(body, d.schedule)
    app = get_queue_app()
    with app.open():
        task = app.configure_task(name=task_name(name), queue=QUEUE)
        for slot in slots:
            task.defer(timestamp=int(slot.timestamp()))
    return {
        "job": name,
        "enqueued": len(slots),
        "slots": [s.isoformat() for s in slots],
    }


@router.get("/{name}/runs", response_model=RunsBody)
def runs(session: SessionDep, name: str, limit: int = Query(20, ge=1, le=200)) -> dict:
    if session.get(JobDefinition, name) is None:
        raise not_found(f"job {name}")
    rows = session.scalars(
        select(JobRun)
        .where(JobRun.definition == name)
        .order_by(JobRun.started_at.desc(), JobRun.id.desc())
        .limit(limit)
    ).all()
    return {
        "rows": [
            {
                "started_at": iso(r.started_at),
                "duration_s": (
                    (r.finished_at - r.started_at).total_seconds()
                    if r.finished_at is not None
                    else None
                ),
                "status": r.status,
                "counts": r.counts,
                "error": r.error,
            }
            for r in rows
        ]
    }
