"""procrastinate app (D26): one periodic task per scheduled job, in schema jobs."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import procrastinate
import psycopg

from app.worker.config import Schedule, conninfo
from app.worker.jobs import REGISTRY, Job, TransientError, execute
from app.worker.routines import register_routines

QUEUE = "jobs"
# Exponential backoff for transient errors only (spec 05: 3 tries).
RETRY = procrastinate.RetryStrategy(
    max_attempts=3, exponential_wait=5, retry_exceptions={TransientError}
)


def task_name(job: str) -> str:
    return f"job.{job}"


def _run(job: Job, tz: str, timestamp: int) -> None:
    slot = dt.datetime.fromtimestamp(timestamp, ZoneInfo(tz))
    with psycopg.connect(conninfo()) as conn:
        execute(conn, job, slot)


def build_app(schedule: Schedule, connector: procrastinate.BaseConnector | None = None):
    """App with a periodic task per scheduled job (unknown job names are an error)."""
    register_routines(schedule)
    app = procrastinate.App(
        connector=connector
        or procrastinate.PsycopgConnector(conninfo=conninfo(search_path="jobs"))
    )
    for spec in schedule.jobs.values():
        job = REGISTRY.get(spec.name)
        if job is None:
            raise ValueError(f"schedule names unknown job {spec.name!r}")

        def make(job: Job = job, cron: str = spec.cron) -> None:
            def task(timestamp: int) -> None:
                _run(job, schedule.timezone, timestamp)

            task.__name__ = f"run_{job.name}"
            app.periodic(cron=cron, periodic_id=job.name, tzinfo=schedule.timezone)(
                app.task(
                    name=task_name(job.name),
                    queue=QUEUE,
                    retry=RETRY,
                    queueing_lock=job.name,
                )(task)
            )

        make()
    return app
