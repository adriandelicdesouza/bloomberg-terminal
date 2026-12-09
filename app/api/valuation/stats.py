"""Small statistics on historical series, shared by the DCF history endpoints.

Decimal throughout. A band needs two observations, so the sd is None below that.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

_CENT = Decimal("0.01")


def band(values: list[Decimal]) -> dict[str, Any]:
    """Mean and sample sd of ``values`` (display units), to 0.01."""
    n = len(values)
    if n == 0:
        return {"mean": None, "sd": None, "n": 0}
    mean = sum(values, Decimal(0)) / n
    if n < 2:
        return {"mean": str(mean.quantize(_CENT)), "sd": None, "n": n}
    var = sum(((v - mean) ** 2 for v in values), Decimal(0)) / (n - 1)
    return {
        "mean": str(mean.quantize(_CENT)),
        "sd": str(var.sqrt().quantize(_CENT)),
        "n": n,
    }
