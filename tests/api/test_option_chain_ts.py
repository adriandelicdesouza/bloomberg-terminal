"""latest_chain_snapshot_ts skips tiny intraday held-option snapshots."""

from __future__ import annotations

import datetime as dt

from app.api.option_chain import latest_chain_snapshot_ts
from tests.api.conftest import add_contract, add_snapshot, add_stock, needs_db

pytestmark = needs_db

FULL = dt.datetime(2026, 12, 24, 21, 0, tzinfo=dt.UTC)
INTRADAY = dt.datetime(2026, 12, 28, 15, 15, tzinfo=dt.UTC)
EXPIRY = dt.date(2027, 1, 22)


def test_full_chain_wins_over_newer_one_row_snapshot(session_factory):
    with session_factory() as s:
        und = add_stock(s, "NVDA")
        contracts = [
            add_contract(s, und, str(100 + 10 * i), "C", EXPIRY) for i in range(24)
        ]
        for c in contracts:
            add_snapshot(s, und, c, FULL, "1.00", "1.10")
        add_snapshot(s, und, contracts[0], INTRADAY, "1.05", "1.15")
        s.commit()
        assert latest_chain_snapshot_ts(s, und.id) == FULL
        # ``before`` only considers snapshots strictly earlier.
        assert latest_chain_snapshot_ts(s, und.id, before=FULL) is None
        later = INTRADAY + dt.timedelta(minutes=1)
        assert latest_chain_snapshot_ts(s, und.id, before=later) == FULL


def test_single_row_fallback_and_empty(session_factory):
    with session_factory() as s:
        und = add_stock(s, "HELD")
        assert latest_chain_snapshot_ts(s, und.id) is None
        c = add_contract(s, und, "50", "C", EXPIRY)
        add_snapshot(s, und, c, FULL, "1.00", "1.10")
        add_snapshot(s, und, c, INTRADAY, "1.05", "1.15")
        s.commit()
        assert latest_chain_snapshot_ts(s, und.id) == INTRADAY
