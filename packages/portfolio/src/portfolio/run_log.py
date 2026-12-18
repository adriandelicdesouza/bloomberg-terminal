"""Run history: a stable hash of every input to an optimiser run (spec 04).

The database table is append-only and lives in the app layer. This module only makes
the hash, so the same inputs always give the same value. Decimals are written as
strings, so no float rounding can change the hash.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any


def _canon(v: Any) -> Any:
    if isinstance(v, Decimal):
        return {"dec": str(v)}
    if isinstance(v, date):
        return {"date": v.isoformat()}
    if isinstance(v, Mapping):
        return {str(k): _canon(v[k]) for k in sorted(v, key=str)}
    if isinstance(v, (list, tuple)):
        return [_canon(x) for x in v]
    if v is None or isinstance(v, (str, int, bool)):
        return v
    raise TypeError(f"cannot hash {type(v).__name__}")


def input_hash(inputs: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON of the run inputs."""
    blob = json.dumps(_canon(inputs), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()
