"""Number post-check: draft figures must appear in the referenced tool results."""

from __future__ import annotations

import json
import re
from typing import Any

_NUM = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?%?")


def _canon(tok: str) -> str:
    t = tok.replace(",", "").rstrip("%")
    if "." in t:
        t = t.rstrip("0").rstrip(".")
    return t or "0"


def numbers(text: str) -> set[str]:
    return {_canon(m) for m in _NUM.findall(text)}


def unmatched_figures(body: str, tool_calls: Any) -> list[str]:
    """Figures in ``body`` absent from the serialised ``tool_calls``. Sorted."""
    allowed = numbers(json.dumps(tool_calls, default=str))
    return sorted(numbers(body) - allowed)
