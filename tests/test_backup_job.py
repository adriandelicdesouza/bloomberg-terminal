"""Nightly database backup job (#144)."""

import datetime as dt
import subprocess
from zoneinfo import ZoneInfo

import pytest

from app.worker import jobs
from app.worker.backup import rotate, run_backup
from app.worker.config import load_schedule
from app.worker.jobs import TransientError

TZ = ZoneInfo("America/Toronto")
TODAY = dt.date(2026, 12, 7)
SLOT = dt.datetime(2026, 12, 7, 3, 15, tzinfo=TZ)


class FakeRunner:
    def __init__(self, dump_rc=0, listing="1; TABLE public x\n2; TABLE ref y\n"):
        self.calls, self.dump_rc, self.listing = [], dump_rc, listing

    def __call__(self, args, env, **kw):
        self.calls.append((args, env))
        if args[0] == "pg_dump":
            if self.dump_rc == 0:
                open(args[args.index("--file") + 1], "wb").write(b"PGDMP fake")
            return subprocess.CompletedProcess(
                args, self.dump_rc, "", "connection refused"
            )
        return subprocess.CompletedProcess(args, 0, self.listing, "")


def env_for(tmp_path, keep="3"):
    pw = tmp_path / "pw"
    pw.write_text("s3cret\n")
    return {
        "BACKUP_DIR": str(tmp_path / "b"),
        "BACKUP_KEEP": keep,
        "PGHOST": "db",
        "PGUSER": "platform",
        "PGPASSWORD_FILE": str(pw),
        "PATH": "/usr/bin",
    }


def test_registered_and_scheduled_at_0315_toronto():
    assert "db_backup" in jobs.REGISTRY
    s = load_schedule()
    assert s.jobs["db_backup"].cron == "15 3 * * *" and s.jobs["db_backup"].daily
    assert jobs.REGISTRY["db_backup"].key(SLOT) == "db_backup:2026-12-07"


def test_dump_written_verified_and_password_not_on_command_line(tmp_path):
    runner = FakeRunner()
    out = run_backup({"slot": SLOT}, env_for(tmp_path), today=TODAY, runner=runner)
    assert out["dumps"] == 1 and out["entries"] == 2
    assert (tmp_path / "b" / "platform-2026-12-07.dump").read_bytes() == b"PGDMP fake"
    assert not list((tmp_path / "b").glob(".*partial"))
    args, env = runner.calls[0]
    assert "s3cret" not in " ".join(args) and env["PGPASSWORD"] == "s3cret"
    assert "--format=custom" in args


def test_failed_dump_is_transient_and_leaves_no_file(tmp_path):
    with pytest.raises(TransientError, match="connection refused"):
        run_backup(
            {"slot": SLOT}, env_for(tmp_path), today=TODAY, runner=FakeRunner(dump_rc=1)
        )
    assert list((tmp_path / "b").iterdir()) == []


def test_unreadable_dump_fails(tmp_path):
    with pytest.raises(RuntimeError, match="unreadable"):
        run_backup(
            {"slot": SLOT},
            env_for(tmp_path),
            today=TODAY,
            runner=FakeRunner(listing=""),
        )
    assert list((tmp_path / "b").iterdir()) == []


def test_backfill_of_past_dates_writes_nothing(tmp_path):
    runner = FakeRunner()
    for days in range(1, 31):  # a 30-day backfill window
        slot = SLOT - dt.timedelta(days=days)
        assert run_backup(
            {"slot": slot}, env_for(tmp_path), today=TODAY, runner=runner
        ) == {
            "dumps": 0,
            "skipped_past_date": 1,
        }
    assert runner.calls == []


def test_rotation_keeps_newest_n_and_ignores_other_files(tmp_path):
    for d in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
        (tmp_path / f"platform-{d}.dump").write_bytes(b"x")
    (tmp_path / "forex-2026-12-01.tar").write_bytes(b"keep me")
    removed = rotate(tmp_path, 2)
    assert [p.name for p in removed] == [
        "platform-2026-12-01.dump",
        "platform-2026-12-02.dump",
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "forex-2026-12-01.tar",
        "platform-2026-12-03.dump",
        "platform-2026-12-04.dump",
    ]
