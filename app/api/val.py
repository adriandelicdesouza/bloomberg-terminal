"""The tagged Val envelope every M3 read returns (state-and-data.md).

``ok`` carries a value with its source and as-of date. ``unavailable`` carries
the reason and no value: a missing number is never shown as zero.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class Val[T](BaseModel):
    status: Literal["ok", "stale", "unavailable", "warming_up"]
    value: T | None = None
    reason: str | None = None
    source: str | None = None
    as_of: str | None = None


def ok_val(value, source: str, as_of: str | None) -> dict:
    return {"status": "ok", "value": value, "source": source, "as_of": as_of}


def unavailable_val(reason: str) -> dict:
    return {"status": "unavailable", "reason": reason}
