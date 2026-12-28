"""Pick the snapshot timestamp of an underlying's full option chain.

Intraday held-option marks write 1-row snapshots into ``option_chain_snapshots``;
a raw ``max(snapshot_ts)`` would select one of those instead of the full chain.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.db.models_market import OptionChainSnapshot


def latest_chain_snapshot_ts(
    session: Session, underlying_id: int, *, before: dt.datetime | None = None
) -> dt.datetime | None:
    """Newest ``snapshot_ts`` whose row count is at least a tenth of the peak.

    ``before`` restricts to ``snapshot_ts < before``. Falls back to the newest
    snapshot when the underlying only has tiny snapshots. Runs as a single
    ``session.scalar(...)`` query.
    """
    cond = [OptionChainSnapshot.underlying_id == underlying_id]
    if before is not None:
        cond.append(OptionChainSnapshot.snapshot_ts < before)
    counts = (
        select(
            OptionChainSnapshot.snapshot_ts.label("ts"),
            func.count().label("n"),
        )
        .where(*cond)
        .group_by(OptionChainSnapshot.snapshot_ts)
        .subquery()
    )
    peak = select(func.max(counts.c.n)).scalar_subquery()
    threshold = case(
        (peak >= 20, peak / 10),
        (peak >= 2, 2),
        else_=1,
    )
    return session.scalar(select(func.max(counts.c.ts)).where(counts.c.n >= threshold))
