"""Job: nightly database backup (D20, issue #144).

``pg_dump --format=custom`` of the platform database into ``BACKUP_DIR`` as
``platform-YYYY-MM-DD.dump`` (Toronto date of the slot), written to a temporary name,
checked with ``pg_restore --list`` and then renamed, so a half-written file never
looks like a backup. The newest ``BACKUP_KEEP`` (default 14) dumps are kept; older
``platform-*.dump`` files in that directory are removed. Nothing else is touched (the
forex Parquet backup keeps its own schedule).

Idempotency key ``db_backup:YYYY-MM-DD``. A past date (backfill) cannot be backed up
after the fact: the run records ``skipped_past_date`` instead of writing a dump that
would claim an earlier date. The password is passed to pg_dump through the
environment (PGPASSWORD), never on the command line.

Restore into a scratch database (documented in app/worker/README.md):
``createdb scratch && pg_restore --dbname=scratch --no-owner platform-YYYY-MM-DD.dump``.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.worker.jobs import Job, TransientError, register, slot_key

NAME = "db_backup"
PATTERN = re.compile(r"^platform-(\d{4}-\d{2}-\d{2})\.dump$")
TZ = ZoneInfo("America/Toronto")


def _settings(env: Mapping[str, str]) -> tuple[Path, int]:
    return Path(env.get("BACKUP_DIR", "/backups")), int(env.get("BACKUP_KEEP", "14"))


def _pg_env(env: Mapping[str, str]) -> dict[str, str]:
    """libpq env for pg_dump: DATABASE_URL or PG* plus the password file's contents."""
    out = {k: v for k, v in env.items() if k in ("PATH", "HOME", "LANG", "TZ")}
    for key in ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER"):
        if key in env:
            out[key] = env[key]
    pw_file = env.get("PGPASSWORD_FILE") or env.get("POSTGRES_PASSWORD_FILE")
    if pw_file:
        out["PGPASSWORD"] = Path(pw_file).read_text(encoding="utf-8").strip()
    return out


def _target(env: Mapping[str, str]) -> list[str]:
    url = env.get("DATABASE_URL")
    return (
        ["--dbname", url.replace("postgresql+psycopg://", "postgresql://")]
        if url
        else []
    )


def rotate(directory: Path, keep: int) -> list[Path]:
    """Remove all but the newest `keep` platform-*.dump files; return those removed."""
    dumps = sorted(p for p in directory.iterdir() if PATTERN.match(p.name))
    removed = dumps[:-keep] if keep > 0 else []
    for p in removed:
        p.unlink()
    return removed


def run_backup(
    params: Mapping[str, Any],
    env: Mapping[str, str] | None = None,
    today: dt.date | None = None,
    runner=subprocess.run,
) -> Mapping[str, int]:
    env = os.environ if env is None else env
    slot: dt.datetime = params["slot"]
    day = slot.astimezone(TZ).date()
    if day < (today or dt.datetime.now(TZ).date()):
        return {"dumps": 0, "skipped_past_date": 1}
    directory, keep = _settings(env)
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / f"platform-{day.isoformat()}.dump"
    tmp = directory / f".{final.name}.partial"
    pg = _pg_env(env)
    dump = runner(
        ["pg_dump", "--format=custom", "--no-owner", "--file", str(tmp), *_target(env)],
        env=pg,
        capture_output=True,
        text=True,
        check=False,
    )
    if dump.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise TransientError(f"pg_dump failed: {dump.stderr.strip()[:300]}")
    listing = runner(
        ["pg_restore", "--list", str(tmp)],
        env=pg,
        capture_output=True,
        text=True,
        check=False,
    )
    if listing.returncode != 0 or not listing.stdout.strip():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"dump unreadable: {listing.stderr.strip()[:300]}")
    tmp.replace(final)
    removed = rotate(directory, keep)
    entries = sum(
        1 for line in listing.stdout.splitlines() if line and not line.startswith(";")
    )
    return {
        "dumps": 1,
        "bytes": final.stat().st_size,
        "entries": entries,
        "removed": len(removed),
    }


register(Job(NAME, run_backup, slot_key(NAME, "day")))
