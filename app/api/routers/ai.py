"""AI drafts read endpoint. The AI runner ships disabled (CLAUDE.md, D22).

Until the runner is switched on there are no drafts. The read answers an honest
unavailable instead of a 404, so the VAL page shows the reason.
"""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.val import Val, unavailable_val

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.get("/drafts", response_model=Val[dict])
def drafts(
    subject: int | None = Query(None),
    kind: str | None = Query(None),
    latest: int | None = Query(None),
) -> dict:
    return unavailable_val(
        "AI runner disabled (AI_RUNNER_ENABLED=0): drafts stay off until it is "
        "switched on (D22)"
    )
