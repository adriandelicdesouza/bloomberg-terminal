"""Option rows in PORT: bid, ask and IV come from the latest chain snapshot.

A missing field is unavailable, never zero, and an ok value keeps its snapshot time.
"""

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

from app.api.routers.pf_holdings import _snap_value


def test_missing_snapshot_is_unavailable():
    out = _snap_value(None, None, "bid")
    assert out["status"] == "unavailable"


def test_missing_field_is_unavailable_not_zero():
    snap = SimpleNamespace(snapshot_ts=dt.datetime(2026, 12, 21, 16, tzinfo=dt.UTC))
    out = _snap_value(snap, None, "ask")
    assert out["status"] == "unavailable"
    assert "ask" in out["reason"]


def test_present_field_keeps_value_and_snapshot_time():
    snap = SimpleNamespace(snapshot_ts=dt.datetime(2026, 12, 21, 16, tzinfo=dt.UTC))
    out = _snap_value(snap, Decimal("1.25"), "bid")
    assert out["status"] == "ok"
    assert out["value"] == "1.25"
    assert out["as_of"].startswith("2026-12-21T16:00")
