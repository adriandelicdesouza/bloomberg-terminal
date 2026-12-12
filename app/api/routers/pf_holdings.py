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
from sqlalchemy import select, text

from app.api.db.models_market import PriceDaily
from app.api.db.models_ref import Instrument
from app.api.deps import SessionDep, iso, unavailable
from app.api.routers.pf import overview
from app.api.val import ok_val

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


def _classifications(session: SessionDep, ids: list[int]) -> dict[int, dict[str, Any]]:
    """Latest sector and industry per instrument, with source and retrieval time."""
    if not ids:
        return {}
    rows = session.execute(
        text(
            "SELECT instrument_id, sector, industry, source, retrieved_at "
            "FROM ref.instrument_classifications WHERE instrument_id = ANY(:ids)"
        ),
        {"ids": ids},
    ).all()
    return {
        int(r[0]): {
            "sector": r[1],
            "industry": r[2],
            "source": r[3],
            "as_of": r[4].isoformat() if r[4] is not None else None,
        }
        for r in rows
    }


UNCLASSIFIED = "Unclassified"


def coverage_of(kind: str) -> str:
    """Coverage: the instrument's asset class (equity, ETF, option, bond, FX, cash)."""
    return _KIND_CLASS.get(kind, "OTHER")


def subgroup_of(kind: str, sector: str | None) -> str:
    """Subgroup: the sector for an equity with one stored; other kinds are their own
    coverage, so an ETF or option is never shown as a sector it does not have."""
    if kind == "equity":
        return sector or UNCLASSIFIED
    return coverage_of(kind)


@router.get("/holdings")
def _day_change(session: SessionDep, ids: list[int]) -> dict[int, dict]:
    """Percent change from the last two stored daily closes, per instrument.

    Same basis as the market overview movers. Instruments with fewer than two
    closes get no entry."""
    if not ids:
        return {}
    rows = session.execute(
        select(
            PriceDaily.instrument_id,
            PriceDaily.trade_date,
            PriceDaily.close,
            PriceDaily.source,
        )
        .where(PriceDaily.instrument_id.in_(ids))
        .order_by(PriceDaily.instrument_id, PriceDaily.trade_date.desc())
    ).all()
    latest: dict[int, list] = {}
    for r in rows:
        bucket = latest.setdefault(r.instrument_id, [])
        if len(bucket) < 2:
            bucket.append(r)
    out: dict[int, dict] = {}
    for iid, bucket in latest.items():
        if len(bucket) < 2 or bucket[1].close == 0:
            continue
        last, prev = bucket[0], bucket[1]
        chg = ((last.close / prev.close - 1) * 100).quantize(Decimal("0.01"))
        out[iid] = ok_val(format(chg, "f"), last.source, iso(last.trade_date))
    return out


def holdings(session: SessionDep, account: str = "MAIN") -> dict:
    ov = overview(session, account)
    if ov.get("status") == "unavailable":
        return {
            "rows": [],
            "totals": _totals_unavailable(ov.get("reason") or "no ledger"),
            "as_of": None,
        }
    items = ov.get("positions", [])
    ids = [int(i["instrument_id"]) for i in items]
    names = _names(session, ids)
    classes = _classifications(session, ids)
    day = _day_change(session, ids)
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
                "coverage": coverage_of(inst.kind if inst else ""),
                "subgroup": subgroup_of(
                    inst.kind if inst else "",
                    classes.get(iid, {}).get("sector"),
                ),
                "qty": it["quantity"],
                "currency": it["currency"],
                "last": last,
                "mv_usd": mv
                if mv is not None
                else unavailable("no mark stored for this instrument"),
                "day_pnl_pct": day.get(
                    iid,
                    unavailable(
                        "fewer than two stored daily closes for this instrument"
                    ),
                ),
                "total_pnl_pct": _total_pnl_pct(it),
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


def _total_pnl_pct(it: dict[str, Any]) -> dict[str, Any]:
    """Unrealized P&L over cost basis for an open position, in percent (2 dp).

    Uses the ledger's own unrealized P&L and USD cost basis, so no price is invented.
    Unavailable when there is no mark or the cost basis is zero.
    """
    unreal = it.get("unrealized_usd")
    cost = it.get("cost_basis_usd")
    mark = it.get("mark")
    if not isinstance(unreal, str) or not isinstance(cost, str):
        return unavailable("no mark stored for this instrument")
    basis = Decimal(cost)
    if basis == 0:
        return unavailable("cost basis is zero, so return is not defined")
    pct = (Decimal(unreal) / abs(basis) * 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return {
        "status": "ok",
        "value": str(pct),
        "source": "marks",
        "as_of": mark.get("as_of") if isinstance(mark, dict) else None,
    }


def _totals_unavailable(reason: str) -> dict[str, Any]:
    return {
        "mv_usd": unavailable(reason),
        "day_pnl_usd": unavailable(reason),
        "total_pnl_usd": unavailable(reason),
    }


ALLOC_BY = ("group", "coverage", "subgroup")


@router.get("/allocation")
def allocation(session: SessionDep, account: str = "MAIN", by: str = "group") -> dict:
    """Share of market value by coverage (asset class), subgroup (sector) or group.

    ``group`` is the coverage grouping (kept for the existing tab). Each row lists its
    holdings as ``members`` for drilldown. Unavailable when any position lacks a mark.
    """
    if by not in ALLOC_BY:
        return {
            "status": "unavailable",
            "reason": "by must be one of group, coverage, subgroup",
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
    ids = [int(i["instrument_id"]) for i in items]
    names = _names(session, ids)
    classes = _classifications(session, ids)
    buckets: dict[str, Decimal] = {}
    members: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        mv = _as_val(it.get("market_value_usd"), it.get("mark"))
        if not _ok_value(mv):
            return {
                "rows": [],
                "as_of": None,
                "status": "unavailable",
                "reason": "some positions have no mark stored",
            }
        iid = int(it["instrument_id"])
        inst = names.get(iid)
        kind = inst.kind if inst else ""
        key = (
            subgroup_of(kind, classes.get(iid, {}).get("sector"))
            if by == "subgroup"
            else coverage_of(kind)
        )
        value = Decimal(mv["value"])
        buckets[key] = buckets.get(key, Decimal(0)) + value
        members.setdefault(key, []).append(
            {
                "display_name": inst.display_symbol if inst else str(iid),
                "instrument_id": str(iid),
                "link": inst.display_symbol if inst else str(iid),
                "mv_usd": mv,
                "value": value,
            }
        )
    total = sum(buckets.values(), Decimal(0))

    def pct_val(value: Decimal) -> dict[str, Any]:
        pct = (value / total * 100) if total else Decimal(0)
        return {
            "status": "ok",
            "value": str(pct.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)),
            "source": "marks",
            "as_of": None,
        }

    rows = []
    for bucket, value in sorted(buckets.items()):
        held = sorted(members[bucket], key=lambda m: m["value"], reverse=True)
        rows.append(
            {
                "bucket": bucket,
                "current_pct": pct_val(value),
                "target_pct": None,
                "diff_pct": None,
                "members": [
                    {
                        "display_name": m["display_name"],
                        "instrument_id": m["instrument_id"],
                        "link": m["link"],
                        "mv_usd": m["mv_usd"],
                        "pct": pct_val(m["value"]),
                    }
                    for m in held
                ],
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
