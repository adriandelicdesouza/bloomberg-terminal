"""Integrity log writes: one append-only row per change, in the caller's transaction.

The caller adds its change and the log row, then commits once. If the change fails, the
log row is not written either.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def log_change(
    session: Session,
    *,
    actor: str,
    action: str,
    entity: str,
    entity_id: int | None,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    reason: str | None = None,
) -> None:
    import json

    session.execute(
        text(
            """
            INSERT INTO pf.integrity_log
                (actor, action, entity, entity_id, before_value, after_value, reason)
            VALUES (:actor, :action, :entity, :entity_id,
                    CAST(:before AS JSONB), CAST(:after AS JSONB), :reason)
            """
        ),
        {
            "actor": actor,
            "action": action,
            "entity": entity,
            "entity_id": entity_id,
            "before": json.dumps(before) if before is not None else None,
            "after": json.dumps(after) if after is not None else None,
            "reason": reason,
        },
    )
