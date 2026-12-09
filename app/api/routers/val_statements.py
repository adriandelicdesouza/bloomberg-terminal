"""Forecast statements from the engine's three-statement roll.

Base case or the yearly driver paths given. Money is in USD millions. Checks say
whether each year balances and ties. Nothing is computed here.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from erp_engine.core.errors import EngineError
from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import SessionDep, iso
from app.api.routers.val import MILLION, _bundle, _parse_paths
from app.api.val import ok_val, unavailable_val
from app.api.valuation import runner
from app.api.valuation.service import Bundle

router = APIRouter(prefix="/api/val", tags=["valuation"])
SOURCE = "erp_engine three-statement"


class ForecastIn(BaseModel):
    paths: dict[str, list[str]] | None = None


def _m(value: Decimal) -> str:
    return str((value / MILLION).quantize(Decimal("0.1")))


@router.post("/{instrument_id}/statements/forecast")
def forecast_statements(
    instrument_id: int, body: ForecastIn, session: SessionDep
) -> dict[str, Any]:
    b = _bundle(session, instrument_id)
    if not isinstance(b, Bundle):
        return b
    try:
        res = runner.run(
            b.assumptions, b.today, trace=False, paths=_parse_paths(body.paths)
        )
    except EngineError as exc:
        return unavailable_val(f"engine refused the inputs: {exc}")
    as_of = iso(b.run.run_ts)
    first_year = b.assumptions.balance_sheet_date.year
    years = []
    for i, st in enumerate(res.statements):
        years.append(
            {
                "year": str(first_year + i + 1),
                "income": {
                    "revenue": _m(st.revenue),
                    "ebit": _m(st.ebit),
                    "da": _m(st.da),
                    "interest": _m(st.interest),
                    "tax": _m(st.tax),
                    "net_income": _m(st.net_income),
                },
                "cash_flow": {
                    "cfo": _m(st.cfo),
                    "capex": _m(st.capex),
                    "cfi": _m(st.cfi),
                    "net_change_in_cash": _m(st.net_change_in_cash),
                    "delta_nwc": _m(st.delta_nwc),
                },
                "balance_sheet": {
                    "cash": _m(st.cash),
                    "operating_current_assets": _m(st.operating_current_assets),
                    "operating_current_liabilities": _m(
                        st.operating_current_liabilities
                    ),
                    "ppe_net": _m(st.ppe_net),
                    "equity": _m(st.equity),
                },
                "unlevered_fcff": _m(st.unlevered_fcff),
                "checks": [
                    {"name": c.name, "difference": str(c.difference), "ok": c.ok}
                    for c in st.checks
                ],
                "checks_ok": all(c.ok for c in st.checks),
            }
        )
    return ok_val(
        {
            "unit": "USD m",
            "years": years,
            "fair_value": str(res.per_share.value.quantize(Decimal("0.01"))),
        },
        SOURCE,
        as_of,
    )
