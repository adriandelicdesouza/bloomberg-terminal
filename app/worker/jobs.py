"""Job registry and execution: every job runs through execute() (records jobs.runs).

A job is a function ``(params) -> counts``. It raises TransientError for errors worth
retrying (network, 5xx, rate limit); any other exception fails the run without retry
(spec 05: no retries for ``terms`` or ``bad_data``).
"""

from __future__ import annotations

import datetime as dt
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from croniter import croniter

from app.worker import runs

JobFn = Callable[[Mapping[str, Any]], Mapping[str, int]]


class TransientError(Exception):
    """A failure that a retry may fix."""


@dataclass(frozen=True)
class Job:
    name: str
    fn: JobFn
    # Idempotency key from the scheduled slot (a Toronto-local datetime).
    key: Callable[[dt.datetime], str]


def slot_key(name: str, granularity: str = "minute") -> Callable[[dt.datetime], str]:
    fmt = {"minute": "%Y-%m-%dT%H:%M", "hour": "%Y-%m-%dT%H", "day": "%Y-%m-%d"}[
        granularity
    ]
    return lambda slot: f"{name}:{slot.strftime(fmt)}"


def slot_trading_date(slot: dt.datetime, tz: str = "America/Toronto") -> dt.date:
    """Resolve the trading date for a scheduled batch slot.

    Slots before noon local time (e.g. the 04:00-06:00 AM Tue-Sat overnight batch)
    stamp the prior weekday; afternoon/evening slots stamp the slot's own date.
    """
    local = slot.astimezone(ZoneInfo(tz)) if slot.tzinfo else slot
    d = local.date()
    if local.hour >= 12:
        return d
    d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


REGISTRY: dict[str, Job] = {}


def register(job: Job) -> Job:
    if job.name in REGISTRY:
        raise ValueError(f"duplicate job {job.name}")
    REGISTRY[job.name] = job
    return job


def _heartbeat(params: Mapping[str, Any]) -> Mapping[str, int]:
    return {"beats": 1}


register(Job("heartbeat", _heartbeat, slot_key("heartbeat")))


@dataclass(frozen=True)
class Outcome:
    status: str  # "succeeded", "failed", "skipped"
    run_id: int | None
    error: str | None = None


def execute(
    conn: psycopg.Connection,
    job: Job,
    slot: dt.datetime,
    params: Mapping[str, Any] | None = None,
) -> Outcome:
    """Run one job for one slot. The same key again is a no-op ("skipped")."""
    key = job.key(slot)
    run_id = runs.start_run(
        conn, job.name, key, {"slot": slot.isoformat(), **(params or {})}
    )
    conn.commit()
    if run_id is None:
        return Outcome("skipped", None)
    try:
        counts = job.fn({"slot": slot, **(params or {}), "run_id": run_id})
    except Exception as exc:
        runs.finish_run(
            conn,
            run_id,
            "failed",
            error=f"{type(exc).__name__}: {exc}",
            log_excerpt=traceback.format_exc()[-2000:],
        )
        conn.commit()
        if isinstance(exc, TransientError):
            raise
        return Outcome("failed", run_id, str(exc))
    runs.finish_run(conn, run_id, "succeeded", counts=counts)
    conn.commit()
    return Outcome("succeeded", run_id)


def last_slot(cron: str, tz: str, now: dt.datetime) -> dt.datetime:
    """The latest scheduled slot at or before ``now``, in the schedule's zone."""
    local = now.astimezone(ZoneInfo(tz))
    itr = croniter(cron, local + dt.timedelta(seconds=1))
    return itr.get_prev(dt.datetime)


def missed_slot(
    conn: psycopg.Connection, job: Job, cron: str, tz: str, now: dt.datetime
) -> dt.datetime | None:
    """Missed-run rule: after downtime a daily job runs once, latest slot only."""
    slot = last_slot(cron, tz, now)
    return None if runs.last_success_key(conn, job.name, job.key(slot)) else slot


# Job modules register themselves on import (kept last to avoid a cycle).
from app.worker import alerts_check as _alerts_check  # noqa: E402, F401
from app.worker import backup as _backup  # noqa: E402, F401
from app.worker import chains as _chains  # noqa: E402, F401
from app.worker import classify as _classify  # noqa: E402, F401
from app.worker import digest as _digest  # noqa: E402, F401
from app.worker import econ as _econ  # noqa: E402, F401
from app.worker import filings as _filings  # noqa: E402, F401
from app.worker import forex_pull as _forex_pull  # noqa: E402, F401
from app.worker import holdings_check as _holdings_check  # noqa: E402, F401
from app.worker import market_warm as _market_warm  # noqa: E402, F401
from app.worker import option_marks_intraday as _omi  # noqa: E402, F401
from app.worker import options_expiry as _options_expiry  # noqa: E402, F401
from app.worker import ownership as _ownership  # noqa: E402, F401
from app.worker import pred as _pred  # noqa: E402, F401
from app.worker import prices as _prices  # noqa: E402, F401
from app.worker import quote_history as _quote_history  # noqa: E402, F401
from app.worker import revalue as _revalue  # noqa: E402, F401
from app.worker import tp_sl_check as _tp_sl_check  # noqa: E402, F401
