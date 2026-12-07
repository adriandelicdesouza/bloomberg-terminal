"""fxdata CLI: backfill | pull | health | backup."""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import subprocess
import sys
import tarfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from forex.paths import DATA_DIR

from . import dukascopy as dk
from . import store

ROOT = dk.ROOT
LOCK = DATA_DIR / ".lock"
STATUS = ROOT / "logs" / "status.json"
NY = ZoneInfo("America/New_York")


def log(msg: str) -> None:
    print(f"{dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M:%S}Z {msg}", flush=True)


def market_open(now: dt.datetime | None = None) -> bool:
    """FX trades Sun 17:00 ET to Fri 17:00 ET."""
    ny = (now or dt.datetime.now(dt.UTC)).astimezone(NY)
    wd = ny.weekday()  # Mon=0 .. Sun=6
    if wd == 5:
        return False
    if wd == 6:
        return ny.hour >= 17
    if wd == 4:
        return ny.hour < 17
    return True


def lock_or_exit():
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    fh = open(LOCK, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("another data job holds the lock; exiting")
        sys.exit(0)
    return fh


def fetch_range(
    days: list[dt.date], force: bool, workers: int = 1
) -> tuple[dict, list[dt.date]]:
    """Fetch days (Saturdays skipped: no FX data). Returns (status counts, failed days)."""
    todo = [d for d in days if d.weekday() != 5]
    counts: dict[str, int] = {}
    failed: list[dt.date] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for d, r in zip(
            todo,
            ex.map(lambda d: dk.fetch_day(d, force=force, log=log), todo),
            strict=False,
        ):
            counts[r] = counts.get(r, 0) + 1
            if r == "failed":
                failed.append(d)
    return counts, failed


def cmd_backfill(a) -> None:
    _lock = lock_or_exit()
    start = dt.date.fromisoformat(a.start)
    end = dt.datetime.now(dt.UTC).date()
    months = sorted(
        {
            (d.year, d.month)
            for d in (
                start + dt.timedelta(days=i) for i in range((end - start).days + 1)
            )
        },
        reverse=True,
    )
    all_failed: list[dt.date] = []
    for y, m in months:  # newest first so charts work early
        days = [d for d in store.month_days(y, m) if start <= d <= end]
        counts, failed = fetch_range(days, force=False, workers=a.workers)
        info = store.build_month(y, m, log=log)
        log(f"month {y}-{m:02d} fetched={counts} built={info}")
        all_failed += failed
    if all_failed:  # one more pass over failed days
        log(f"retrying {len(all_failed)} failed days")
        counts, still = fetch_range(all_failed, force=False, workers=a.workers)
        for y, m in sorted({(d.year, d.month) for d in all_failed}):
            store.build_month(y, m, log=log)
        log(f"retry result {counts}; still failed: {[str(d) for d in still]}")
    log("backfill complete")


def cmd_pull(a) -> None:
    if a.if_open and not market_open():
        log("market closed; skipping")
        return
    _lock = lock_or_exit()
    end = dt.datetime.now(dt.UTC).date()
    days = [end - dt.timedelta(days=i) for i in range(a.days - 1, -1, -1)]
    counts, failed = fetch_range(days, force=a.force, workers=a.workers)
    if failed:
        log(f"failed days: {[str(d) for d in failed]}")
    for y, m in sorted({(d.year, d.month) for d in days}):
        info = store.build_month(y, m, log=log)
        log(f"built {info}")
    log(f"pull done {counts}")


def _http_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status == 200
    except Exception:
        return False


def _tunnel_state(
    wait_s: int = 60,
    poll_s: float = 5.0,
    *,
    run=subprocess.run,
    clock=time.monotonic,
    sleep=time.sleep,
) -> str:
    """Return cloudflared's state, waiting up to wait_s for it to become active.

    fx-health runs as a user unit and can fire before the system unit
    cloudflared.service has started after boot, so an immediate "inactive"
    is retried until the deadline before being reported.
    """

    def state() -> str:
        return run(
            ["systemctl", "is-active", "cloudflared"], capture_output=True, text=True
        ).stdout.strip()

    deadline = clock() + wait_s
    current = state()
    while current != "active" and clock() < deadline:
        sleep(poll_s)
        current = state()
    return current


def cmd_health(a) -> None:
    now = dt.datetime.now(dt.UTC)
    files = sorted(store.M15.glob("*.parquet"))
    last = None
    if files:
        df = pd.read_parquet(files[-1])
        if len(df):
            last = df.index.max().to_pydatetime()
    stale_min = round((now - last).total_seconds() / 60, 1) if last else None
    is_open = market_open(now)
    app_ok = _http_ok("http://127.0.0.1:8090/health")
    tunnel = _tunnel_state()
    data_ok = last is not None and (not is_open or stale_min <= 90)
    ok = bool(data_ok and app_ok and tunnel == "active")
    status = {
        "checked_at": now.isoformat(),
        "last_bar": last.isoformat() if last else None,
        "stale_minutes": stale_min,
        "market_open": is_open,
        "data_ok": data_ok,
        "app_ok": app_ok,
        "tunnel": tunnel,
        "ok": ok,
    }
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(json.dumps(status, indent=2))
    print(json.dumps(status))
    sys.exit(0 if ok else 1)


def cmd_backup(a) -> None:
    dest = Path.home() / "forex-backups"
    dest.mkdir(exist_ok=True)
    out = dest / f"forex-{dt.datetime.now():%Y%m%d}.tar.gz"
    with tarfile.open(out, "w:gz") as tf:
        for sub in ("data/m15", "ledger"):
            if (ROOT / sub).exists():
                tf.add(ROOT / sub, arcname=sub)
    for old in sorted(dest.glob("forex-*.tar.gz"))[:-14]:
        old.unlink()
    log(f"backup written {out} ({out.stat().st_size} bytes)")


def main() -> None:
    p = argparse.ArgumentParser(prog="fxdata")
    sp = p.add_subparsers(dest="cmd", required=True)
    b = sp.add_parser("backfill")
    b.add_argument("--start", default="2016-01-01")
    b.add_argument("--workers", type=int, default=6)
    b.set_defaults(fn=cmd_backfill)
    pl = sp.add_parser("pull")
    pl.add_argument("--days", type=int, default=2)
    pl.add_argument("--force", action="store_true")
    pl.add_argument("--workers", type=int, default=3)
    pl.add_argument("--if-open", action="store_true")
    pl.set_defaults(fn=cmd_pull)
    sp.add_parser("health").set_defaults(fn=cmd_health)
    sp.add_parser("backup").set_defaults(fn=cmd_backup)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
