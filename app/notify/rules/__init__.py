"""Rule evaluators for alerts (#147), TP/SL warnings (#148) and holding warnings (#149).

Every evaluator is a pure function over Decimal inputs. Missing inputs yield state
``unavailable`` with a reason; nothing is filled in or fabricated.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class RuleResult:
    state: str  # "armed", "triggered", "hit", "warning", "ok" or "unavailable"
    reason: str | None = None
    detail: Mapping[str, Any] | None = None

    @property
    def fired(self) -> bool:
        return self.state in ("triggered", "hit", "warning")


def unavailable(reason: str) -> RuleResult:
    return RuleResult(UNAVAILABLE, reason)
