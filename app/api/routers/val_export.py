"""Valuation export: a per-ticker tear sheet (PDF) and valuation workbook (XLSX).

The numbers are the VAL ``latest`` payload (``erp_engine`` output,
stored in ``val.runs``).
No valuation maths lives here. When there is no usable valuation the file still
downloads, and it says "Unavailable" with the reason instead of showing blank values.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import Response

from app.api.db.models_ref import Instrument
from app.api.db.models_val import ValuationRun
from app.api.deps import SessionDep, not_found
from app.api.export.pdf import write_pdf
from app.api.export.report import build_report
from app.api.export.xlsx import write_xlsx
from app.api.routers.val import latest

router = APIRouter(prefix="/api/val", tags=["valuation"])

MEDIA = {
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _safe_symbol(symbol: str) -> str:
    return re.sub(r"[^A-Za-z0-9.-]", "_", symbol)[:16] or "instrument"


@router.get("/{instrument_id}/export/{fmt}")
def export_valuation(
    instrument_id: int, fmt: Literal["pdf", "xlsx"], session: SessionDep
) -> Response:
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    payload = latest(instrument_id, session)
    now = dt.datetime.now(dt.UTC)
    body = payload.get("value") if payload.get("status") == "ok" else None
    run_row = None
    if body is not None:
        run_row = session.get(ValuationRun, int(body["run_id"]))
    run = None
    reason = None
    if body is None or run_row is None:
        reason = payload.get("reason") or "no valuation available"
        body = None
    else:
        run = {
            "run_ts": run_row.run_ts.isoformat(),
            "per_share": None if run_row.per_share is None else str(run_row.per_share),
            "enterprise_value": None
            if run_row.enterprise_value is None
            else str(run_row.enterprise_value),
            "equity_value": None
            if run_row.equity_value is None
            else str(run_row.equity_value),
            "input_hash": run_row.input_hash,
            "output_hash": run_row.output_hash,
            "trigger": run_row.trigger,
            "module_versions": run_row.module_versions,
            "inputs": run_row.inputs,
        }
    report = build_report(inst.display_symbol, inst.name, now, body, run, reason)
    data = write_pdf(report) if fmt == "pdf" else write_xlsx(report)
    filename = f"{_safe_symbol(inst.display_symbol)}-valuation.{fmt}"
    return Response(
        content=data,
        media_type=MEDIA[fmt],
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
