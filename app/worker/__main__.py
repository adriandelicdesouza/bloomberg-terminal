"""Worker entry point.

python -m app.worker            run the scheduler and worker
python -m app.worker --check    health check: database and queue reachable (exit 0/1)
python -m app.worker --run JOB [--slot ISO] [--from DATE] [--to DATE]
        run one job now (same code path, idempotent); --from/--to is a backfill window
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import logging
import sys
from zoneinfo import ZoneInfo

import psycopg
from procrastinate import exceptions

from app.worker import runs
from app.worker.config import conninfo, load_schedule
from app.worker.jobs import REGISTRY, execute, missed_slot
from app.worker.queue import build_app, task_name
from app.worker.routines import register_routines

log = logging.getLogger("platform.worker")


def check() -> int:
    try:
        with (
            psycopg.connect(conninfo(), connect_timeout=5) as conn,
            conn.cursor() as cur,
        ):
            cur.execute("SELECT to_regclass('jobs.procrastinate_jobs') IS NOT NULL")
            row = cur.fetchone()
            return 0 if row and row[0] else 1
    except psycopg.Error as exc:
        print(f"worker check failed: {exc}", file=sys.stderr)
        return 1


def run_once(
    name: str,
    slot: str | None,
    start: str | None = None,
    end: str | None = None,
) -> int:
    schedule = load_schedule()
    register_routines(schedule)
    job = REGISTRY[name]
    tz = ZoneInfo(schedule.timezone)
    when = (
        dt.datetime.fromisoformat(slot).astimezone(tz) if slot else dt.datetime.now(tz)
    )
    params = {k: v for k, v in (("from", start), ("to", end)) if v}
    with psycopg.connect(conninfo()) as conn:
        outcome = execute(conn, job, when, params)
    print(f"{name} {when.isoformat()}: {outcome.status}")
    return 0 if outcome.status != "failed" else 1


async def serve() -> None:
    schedule = load_schedule()
    app = build_app(schedule)
    now = dt.datetime.now(dt.UTC)
    with psycopg.connect(conninfo()) as conn:
        runs.upsert_definitions(conn, schedule.jobs)
        conn.commit()
        missed = [
            (spec, slot)
            for spec in schedule.jobs.values()
            if spec.daily
            and (
                slot := missed_slot(
                    conn, REGISTRY[spec.name], spec.cron, schedule.timezone, now
                )
            )
        ]
    async with app.open_async():
        for spec, slot in missed:
            log.info("catching up missed run %s for %s", spec.name, slot.isoformat())
            try:
                await app.tasks[task_name(spec.name)].defer_async(
                    timestamp=int(slot.timestamp())
                )
            except exceptions.AlreadyEnqueued:
                # Already queued (for example before a restart): nothing to add.
                log.info("catch-up for %s skipped: already queued", spec.name)
        await app.run_worker_async(queues=["jobs"], concurrency=1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.worker")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--run", metavar="JOB")
    parser.add_argument("--slot", metavar="ISO")
    parser.add_argument("--from", dest="start", metavar="DATE")
    parser.add_argument("--to", dest="end", metavar="DATE")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    if args.check:
        return check()
    if args.run:
        return run_once(args.run, args.slot, args.start, args.end)
    asyncio.run(serve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
