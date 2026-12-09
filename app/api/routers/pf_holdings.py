"""Portfolio holdings, allocation and holding warnings for the terminal PORT tab.

Built on the ledger overview (``app.api.routers.pf.overview``): the same positions
and marks. A position without a mark reports ``unavailable`` for its value and is
never counted as zero. Totals and allocation are unavailable when any position lacks
a value, so a partial total is never shown as the whole.
"""

from __future__ import annotations

import os
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import APIRouter
from sqlalchemy import select

from app.api.db.models_ref import Instrument
from app.api.deps import SessionDep, unavailable
from app.api.routers.pf import overview

router = APIRouter(prefix="/api/pf", tags=["portfolio"])

_KIND_CLASS = {
    "equity": "EQUITY",
    "etf": "ETF",
    "option": "OPTION",
    "bond": "BOND",
    "fx_pair": "FX",
    "cash": "CASH",
}


def _ok_value(item_val: Any) -> bool:
    return (
        isinstance(item_val, dict)
        and item_val.get("status") == "ok"
        and item_val.get("value") is not None
    )


def _as_val(value: Any, mark: Any) -> Any:
    """Market value from the overview as a Val, dated and sourced from its mark."""
    if value is None or isinstance(value, dict):
        return value
    as_of = mark.get("as_of") if isinstance(mark, dict) else None
    source = mark.get("source") if isinstance(mark, dict) else None
    return {
        "status": "ok",
        "value": str(value),
        "source": source or "",
        "as_of": as_of or "",
    }


def _names(session: SessionDep, ids: list[int]) -> dict[int, Instrument]:
    if not ids:
        return {}
    rows = session.scalars(select(Instrument).where(Instrument.id.in_(ids))).all()
    return {r.id: r for r in rows}


@router.get("/holdings")
def holdings(session: SessionDep, account: str = "MAIN") -> dict:
    ov = overview(session, account)
    if ov.get("status") == "unavailable":
        return {
            "rows": [],
            "totals": _totals_unavailable(ov.get("reason") or "no ledger"),
            "as_of": None,
        }
    items = ov.get("positions", [])
    names = _names(session, [int(i["instrument_id"]) for i in items])
    rows: list[dict[str, Any]] = []
    mv_values: list[Decimal] = []
    all_marked = True
    for it in items:
        iid = int(it["instrument_id"])
        inst = names.get(iid)
        sym = inst.display_symbol if inst else str(iid)
        mv = _as_val(it.get("market_value_usd"), it.get("mark"))
        if _ok_value(mv):
            mv_values.append(Decimal(mv["value"]))
        else:
            all_marked = False
        last = (
            it.get("mark")
            if _ok_value(it.get("mark"))
            else unavailable("no mark stored for this instrument")
        )
        rows.append(
            {
                "id": str(iid),
                "display_name": sym,
                "instrument_id": str(iid),
                "asset_class": _KIND_CLASS.get(inst.kind if inst else "", "OTHER"),
                "qty": it["quantity"],
                "currency": it["currency"],
                "last": last,
                "mv_usd": mv
                if mv is not None
                else unavailable("no mark stored for this instrument"),
                "day_pnl_pct": unavailable("no prior-day mark stored"),
                "total_pnl_pct": unavailable(
                    "total return is not computed for this view yet"
                ),
                "fv_gap_pct": unavailable("no fair value model stored"),
                "tp": None,
                "sl": None,
                "near_sl": False,
                "link": sym,
            }
        )
    if all_marked:
        mv_total = {
            "status": "ok",
            "value": str(sum(mv_values, Decimal(0))),
            "source": "marks",
            "as_of": None,
        }
    else:
        mv_total = unavailable("some positions have no mark stored")
    totals = {
        "mv_usd": mv_total,
        "day_pnl_usd": unavailable("no prior-day mark stored"),
        "total_pnl_usd": unavailable("total P&L is not computed for this view yet"),
    }
    return {"rows": rows, "totals": totals, "as_of": None}


def _totals_unavailable(reason: str) -> dict[str, Any]:
    return {
        "mv_usd": unavailable(reason),
        "day_pnl_usd": unavailable(reason),
        "total_pnl_usd": unavailable(reason),
    }


@router.get("/allocation")
def allocation(session: SessionDep, account: str = "MAIN", by: str = "group") -> dict:
    """Share of market value by instrument kind (the only grouping the ledger has)."""
    if by != "group":
        return {
            "status": "unavailable",
            "reason": "only by=group is available",
            "rows": [],
            "as_of": None,
        }
    ov = overview(session, account)
    if ov.get("status") == "unavailable":
        return {
            "rows": [],
            "as_of": None,
            "status": "unavailable",
            "reason": ov.get("reason"),
        }
    items = ov.get("positions", [])
    names = _names(session, [int(i["instrument_id"]) for i in items])
    buckets: dict[str, Decimal] = {}
    for it in items:
        mv = _as_val(it.get("market_value_usd"), it.get("mark"))
        if not _ok_value(mv):
            return {
                "rows": [],
                "as_of": None,
                "status": "unavailable",
                "reason": "some positions have no mark stored",
            }
        inst = names.get(int(it["instrument_id"]))
        key = _KIND_CLASS.get(inst.kind if inst else "", "OTHER")
        buckets[key] = buckets.get(key, Decimal(0)) + Decimal(mv["value"])
    total = sum(buckets.values(), Decimal(0))
    rows = []
    for bucket, value in sorted(buckets.items()):
        pct = (value / total * 100) if total else Decimal(0)
        rows.append(
            {
                "bucket": bucket,
                "current_pct": {
                    "status": "ok",
                    "value": str(pct.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)),
                    "source": "marks",
                    "as_of": None,
                },
                "target_pct": None,
                "diff_pct": None,
            }
        )
    return {"rows": rows, "as_of": None}


@router.get("/warnings")
def warnings(session: SessionDep, account: str = "MAIN") -> dict:
    ov = overview(session, account)
    items = ov.get("positions", []) if ov.get("status") != "unavailable" else []
    names = _names(session, [int(i["instrument_id"]) for i in items])
    rows = []
    for it in items:
        iid = int(it["instrument_id"])
        if _ok_value(it.get("mark")):
            continue
        sym = names[iid].display_symbol if iid in names else str(iid)
        rows.append(
            {
                "id": f"mark-{iid}",
                "instrument_id": str(iid),
                "severity": "high",
                "message": f"{sym}: no mark stored, so its value is unavailable",
                "link": sym,
            }
        )
    return {
        "rows": rows,
        "notify_outbound_enabled": os.environ.get("NOTIFY_OUTBOUND_ENABLED", "0")
        == "1",
    }
