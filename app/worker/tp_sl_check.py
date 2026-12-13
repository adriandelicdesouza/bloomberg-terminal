"""Job: intraday TP/SL paper close against stored quote history (TRD, D52).

Runs a few minutes after each ``quote_history_record`` run on market days. It reads only
stored quotes, so a late or failed recording run means the check sees older quotes, not
wrong ones. Each order is closed in its own transaction and the rules are in
``app.api.valuation.tp_sl``. A rerun closes nothing twice.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any

from app.api.market_hours import is_us_tp_sl_window
from app.api.valuation.tp_sl import check_active_orders
from app.worker.dburl import database_url, make_session_factory
from app.worker.jobs import Job, register, slot_key

NAME = "tp_sl_check"


def _job(params: Mapping[str, Any]) -> Mapping[str, int]:
    now = params.get("slot") if isinstance(params.get("slot"), dt.datetime) else None
    if params.get("if_open", True) and not is_us_tp_sl_window(now):
        return {"market_closed": 1}
    factory = make_session_factory(database_url())
    with factory() as session:
        return check_active_orders(session)


register(Job(NAME, _job, slot_key(NAME, "minute")))
