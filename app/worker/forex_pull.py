"""forex_live_pull: the 15-minute FX pull (#142), ported from fx-live-pull.timer.

Same behaviour as ``forex.fxdata.cli pull --days 2 --if-open``: skip when FX is closed,
fetch the last N days, rebuild the months they touch in the M15 Parquet store. The
``days`` parameter also gives the 30-day backfill window. The store layout is the
forex package's, so the legacy timers and this job can run side by side during parity.

Failed days fail the run (never reported as success). Another holder of the data lock
is a transient error, so the run is retried rather than exiting the worker.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
from collections.abc import Mapping
from typing import Any

from forex.fxdata import cli as fxcli
from forex.fxdata import dukascopy as dk
from forex.fxdata import store
from forex.paths import DATA_DIR

from app.worker.jobs import Job, TransientError, register, slot_key

NAME = "forex_live_pull"
DEFAULT_DAYS = 2
MAX_DAYS = 60  # covers a 30-day backfill; larger windows are not a schedule


def _digest(path) -> str | None:
    """Content hash of a raw day file, or None when it is absent."""
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _days(params: Mapping[str, Any]) -> int:
    n = int(params.get("days", DEFAULT_DAYS))
    if not 1 <= n <= MAX_DAYS:
        raise ValueError(f"days must be 1..{MAX_DAYS}, got {n}")
    return n


def _job(params: Mapping[str, Any]) -> Mapping[str, int]:
    n = _days(params)
    if params.get("if_open", True) and not fxcli.market_open():
        return {"market_closed": 1}

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock = open(fxcli.LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise TransientError("another forex data job holds the lock") from exc
    try:
        end = dt.datetime.now(dt.UTC).date()
        days = [end - dt.timedelta(days=i) for i in range(n - 1, -1, -1)]
        before = {d: _digest(dk.raw_path(d)) for d in days}
        counts, failed = fxcli.fetch_range(days, force=bool(params.get("force", False)))
        # Rebuild only months whose raw day files changed. A re-download that matches
        # what is stored (the usual case for the last two days) costs no rebuild.
        changed = {
            (d.year, d.month) for d in days if _digest(dk.raw_path(d)) != before[d]
        }
        built = 0
        for y, m in sorted(changed):
            if store.build_month(y, m, log=fxcli.log) is not None:
                built += 1
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()

    if failed:
        names = ", ".join(str(d) for d in failed)
        raise RuntimeError(f"{len(failed)} day(s) failed: {names}")
    out = {f"days_{k}": v for k, v in counts.items()}
    return {**out, "months_built": built}


register(Job(NAME, _job, slot_key(NAME, "minute")))
