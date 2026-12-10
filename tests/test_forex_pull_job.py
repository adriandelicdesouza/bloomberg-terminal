"""forex_live_pull (#142): behaviour with the network and the store faked out.

No provider is called. The lock file lives in a temporary directory.
"""

from __future__ import annotations

import datetime as dt
import fcntl

import pytest
from forex.fxdata import cli as fxcli
from forex.fxdata import store

from app.worker import forex_pull
from app.worker.jobs import TransientError


@pytest.fixture
def fake(monkeypatch, tmp_path):
    calls = {"fetch": [], "build": []}
    monkeypatch.setattr(fxcli, "LOCK", tmp_path / ".lock")
    monkeypatch.setattr(fxcli, "market_open", lambda now=None: True)

    def fetch_range(days, force=False, workers=1):
        calls["fetch"].append((list(days), force))
        return {"ok": len(days)}, []

    def build_month(y, m, log=print):
        calls["build"].append((y, m))
        return {"month": f"{y:04d}-{m:02d}"}

    monkeypatch.setattr(fxcli, "fetch_range", fetch_range)
    monkeypatch.setattr(store, "build_month", build_month)
    return calls


def test_market_closed_skips_without_fetching(fake, monkeypatch) -> None:
    monkeypatch.setattr(fxcli, "market_open", lambda now=None: False)
    assert forex_pull._job({}) == {"market_closed": 1}
    assert fake["fetch"] == []


def test_default_window_is_two_days_and_builds_the_months_it_touches(fake) -> None:
    out = forex_pull._job({})
    days, force = fake["fetch"][0]
    assert len(days) == 2 and force is False
    assert days[-1] == dt.datetime.now(dt.UTC).date()
    assert out["days_ok"] == 2
    assert out["months_built"] == len(fake["build"])


def test_backfill_window_of_30_days(fake) -> None:
    forex_pull._job({"days": 30, "if_open": False, "force": True})
    days, force = fake["fetch"][0]
    assert len(days) == 30 and force is True


@pytest.mark.parametrize("bad", [0, 61, -1])
def test_window_out_of_range_is_refused(fake, bad) -> None:
    with pytest.raises(ValueError):
        forex_pull._job({"days": bad})


def test_failed_days_fail_the_run(fake, monkeypatch) -> None:
    monkeypatch.setattr(
        fxcli,
        "fetch_range",
        lambda days, force=False, workers=1: ({"failed": 1}, [days[0]]),
    )
    with pytest.raises(RuntimeError, match="day\\(s\\) failed"):
        forex_pull._job({})


def test_lock_held_by_another_job_is_transient(fake, tmp_path) -> None:
    holder = open(tmp_path / ".lock", "w")
    fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        with pytest.raises(TransientError):
            forex_pull._job({})
    finally:
        holder.close()


def test_job_is_registered_under_its_name() -> None:
    from app.worker.jobs import REGISTRY

    assert "forex_live_pull" in REGISTRY


def test_only_months_with_changed_raw_files_are_rebuilt(
    fake, monkeypatch, tmp_path
) -> None:
    from forex.fxdata import dukascopy as dk

    monkeypatch.setattr(dk, "RAW", tmp_path / "raw")
    today = dt.datetime.now(dt.UTC).date()
    yesterday = today - dt.timedelta(days=1)
    for d in (today, yesterday):
        p = dk.raw_path(d)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"old")

    def fetch_range(days, force=False, workers=1):
        # Today's file changes; yesterday's re-download matches what is stored.
        dk.raw_path(today).write_bytes(b"new")
        return {"ok": 1, "cached": 1}, []

    monkeypatch.setattr(fxcli, "fetch_range", fetch_range)
    forex_pull._job({})
    assert fake["build"] == [(today.year, today.month)]
