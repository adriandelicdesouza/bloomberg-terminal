"""Worker configuration: schedule file and database connection (env only)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from psycopg.conninfo import make_conninfo

DEFAULT_SCHEDULE = Path(__file__).with_name("schedule.toml")


@dataclass(frozen=True)
class JobSchedule:
    name: str
    cron: str
    description: str
    daily: bool  # daily jobs get the missed-run catch-up


@dataclass(frozen=True)
class Schedule:
    timezone: str
    jobs: dict[str, JobSchedule]


def load_schedule(path: str | os.PathLike[str] | None = None) -> Schedule:
    path = Path(path or os.environ.get("WORKER_SCHEDULE_FILE") or DEFAULT_SCHEDULE)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    jobs = {
        name: JobSchedule(
            name,
            spec["cron"],
            spec.get("description", ""),
            bool(spec.get("daily", True)),
        )
        for name, spec in data.get("jobs", {}).items()
    }
    return Schedule(data.get("timezone", "America/Toronto"), jobs)


def _read_secret(path: str) -> str:
    value = Path(path).read_text(encoding="utf-8").strip()
    if not value:
        raise RuntimeError(f"password file {path} is empty")
    return value


def conninfo(*, search_path: str | None = None) -> str:
    """libpq conninfo from DATABASE_URL or PG* env plus a password file."""
    options = f"-c search_path={search_path}" if search_path else None
    url = os.environ.get("DATABASE_URL")
    if url:
        url = url.replace("postgresql+psycopg://", "postgresql://")
        return make_conninfo(url, options=options) if options else url
    password_file = os.environ.get("PGPASSWORD_FILE") or os.environ.get(
        "POSTGRES_PASSWORD_FILE"
    )
    if not password_file:
        raise RuntimeError(
            "set DATABASE_URL, or PGPASSWORD_FILE / POSTGRES_PASSWORD_FILE"
        )
    kwargs = {
        "host": os.environ.get("PGHOST", "localhost"),
        "port": os.environ.get("PGPORT", "5432"),
        "dbname": os.environ.get("PGDATABASE", "platform"),
        "user": os.environ.get("PGUSER", "platform"),
        "password": _read_secret(password_file),
        "application_name": "platform-worker",
    }
    if options:
        kwargs["options"] = options
    return make_conninfo(**kwargs)
