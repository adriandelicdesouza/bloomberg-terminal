"""Job: option expiry, exercise and cash settlement (TRD, options section).

Runs once per weekday after the close, after ``prices_fx_daily`` has stored the
underlying closes. The rules are in ``app.api.option_expiry``. The key is per day, and
a position the rules have already settled is no longer open in the ledger, so a rerun
writes nothing new.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from zoneinfo import ZoneInfo

from app.api.market_hours import is_us_trading_day
from app.api.option_expiry import run_expiry
from app.worker.dburl import database_url, make_session_factory
from app.worker.jobs import Job, register, slot_key

NAME = "options_expiry"
TZ = ZoneInfo("America/Toronto")


def _job(params: Mapping[str, Any]) -> Mapping[str, int]:
    today = params["slot"].astimezone(TZ).date()
    if params.get("if_open", True) and not is_us_trading_day(today):
        return {"market_closed": 1}
    factory = make_session_factory(database_url())
    with factory() as session:
        counts = run_expiry(session, today).as_dict()
        session.commit()
    return counts


register(Job(NAME, _job, slot_key(NAME, "day")))
