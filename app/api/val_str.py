"""The Val wrapper for response values that may be missing.

See docs/spec/frontend/state-and-data.md.

A value is ``ok`` with its source and as-of date, or ``unavailable`` with a
reason. Nothing here substitutes a number for a missing one.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class Val(BaseModel):
    status: Literal["ok", "stale", "unavailable", "warming_up"]
    value: str | None = None
    reason: str | None = None
    source: str | None = None
    as_of: str | None = None


def ok(value: str, source: str, as_of: str | None) -> Val:
    return Val(status="ok", value=value, source=source, as_of=as_of)


def missing(reason: str, source: str | None = None, as_of: str | None = None) -> Val:
    return Val(status="unavailable", reason=reason, source=source, as_of=as_of)
