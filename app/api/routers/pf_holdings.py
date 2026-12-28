"""Portfolio holdings, allocation and holding warnings for the terminal PORT tab.

Built on the ledger overview (``app.api.routers.pf.overview``): the same positions
and marks. A position without a mark reports ``unavailable`` for its value and is
never counted as zero. Totals and allocation are unavailable when any position lacks
a value, so a partial total is never shown as the whole.
"""

from __future__ import annotations

import datetime as dt
import os
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from platform_data.result import Err
from pydantic import BaseModel
from sqlalchemy import select, text

from app.api.db.fx_daily import fx_to_usd
from app.api.db.models_market import OptionChainSnapshot, PriceDaily
from app.api.db.models_pf import Account, Target
from app.api.db.models_ref import Instrument, OptionContract
from app.api.deps import DecimalStr, SessionDep, dec, iso, not_found, unavailable
from app.api.option_greeks import greeks_for_contract, pin_warning, rollup
from app.api.option_marks import _underlying_spot
from app.api.routers.pf import overview
from app.api.val import ok_val

router = APIRouter(prefix="/api/pf", tags=["portfolio"])

_TZ = ZoneInfo("America/Toronto")

_KIND_CLASS = {
    "equity": "EQUITY",
    "etf": "ETF",
    "option": "OPTION",
    "bond": "BOND",
    "fx_pair": "FX",
    "cash": "FX",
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


def fv_gap_pct(fair: Decimal | None, last: Decimal | None) -> Decimal | None:
    """Fair value over last price in percent; positive means priced below fair value."""
    if fair is None or last is None or last <= 0:
        return None
    return (fair / last - 1) * 100


def _fair_values(session: SessionDep, ids: list[int]) -> dict[int, tuple[Decimal, str]]:
    """Latest good engine run per instrument: (per_share, run date)."""
    if not ids:
        return {}
    rows = session.execute(
        text(
            "SELECT DISTINCT ON (instrument_id) instrument_id, per_share, run_ts "
            "FROM val.runs WHERE instrument_id = ANY(:ids) "
            "AND per_share IS NOT NULL AND error IS NULL "
            "ORDER BY instrument_id, run_ts DESC"
        ),
        {"ids": ids},
    ).all()
    return {int(r[0]): (Decimal(r[1]), r[2].date().isoformat()) for r in rows}


def _active_levels(
    session: SessionDep, account: str, ids: list[int]
) -> dict[int, tuple[Decimal | None, Decimal | None, str]]:
    """Active paper TP/SL per instrument: (tp_price, sl_price, direction)."""
    if not ids:
        return {}
    rows = session.execute(
        text(
            "SELECT o.instrument_id, o.tp_price, o.sl_price, o.direction "
            "FROM pf.orders o JOIN pf.accounts a ON a.id = o.account_id "
            "WHERE a.name = :acct AND o.status = 'active' "
            "AND o.instrument_id = ANY(:ids) ORDER BY o.id"
        ),
        {"acct": account, "ids": ids},
    ).all()
    return {
        int(r[0]): (
            None if r[1] is None else Decimal(r[1]),
            None if r[2] is None else Decimal(r[2]),
            r[3],
        )
        for r in rows
    }


def _snap_value(snap: Any, value: Any, label: str) -> dict[str, Any]:
    """One snapshot field as an ok value (with its snapshot time) or unavailable."""
    if snap is None or value is None:
        return unavailable(f"no {label} in the latest chain snapshot")
    return ok_val(str(value), "chain snapshot", snap.snapshot_ts.isoformat())


def _option_quotes(
    session: SessionDep, ids: list[int], today: Any
) -> dict[int, dict[str, Any]]:
    """Latest chain snapshot per option contract: bid, ask, IV and days to expiry.

    Each value keeps its vendor source and snapshot time. Greeks are not stored in
    the chain, so delta, gamma, theta and vega are model values (model_crr or
    model_bsm) labelled with their inputs, or unavailable (#745).
    """
    if not ids:
        return {}
    contracts = {
        c.instrument_id: c
        for c in session.scalars(
            select(OptionContract).where(OptionContract.instrument_id.in_(ids))
        )
    }
    out: dict[int, dict[str, Any]] = {}
    for cid, oc in contracts.items():
        snap = session.scalar(
            select(OptionChainSnapshot)
            .where(OptionChainSnapshot.contract_id == cid)
            .order_by(OptionChainSnapshot.snapshot_ts.desc())
            .limit(1)
        )
        out[cid] = {
            "bid": _snap_value(snap, snap.bid if snap else None, "bid"),
            "ask": _snap_value(snap, snap.ask if snap else None, "ask"),
            "iv": _snap_value(snap, snap.iv_vendor if snap else None, "implied vol"),
            "dte": ok_val(str((oc.expiry - today).days), "contract expiry", None)
            if oc.expiry >= today
            else unavailable("contract has expired"),
        } | greeks_for_contract(session, oc, snap, today)
    return out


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
    ids = [int(i["instrument_id"]) for i in items]
    names = _names(session, ids)
    classes = _classifications(session, ids)
    day = _day_change(session, ids)
    fair = _fair_values(session, ids)
    levels = _active_levels(session, account, ids)
    option_ids = [i for i in ids if names.get(i) and names[i].kind == "option"]
    quotes = _option_quotes(session, option_ids, dt.datetime.now(_TZ).date())
    raws = {i: q.pop("_raw", None) for i, q in quotes.items()}
    net_greeks = _net_greeks(session, items, names, raws)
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
        fv_val, tp_val, sl_val, near_sl = _fv_and_levels(
            fair.get(iid), levels.get(iid), last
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
                "fv_gap_pct": fv_val,
                "tp": tp_val,
                "sl": sl_val,
                "near_sl": near_sl,
                "option": quotes.get(iid)
                or (
                    None
                    if inst is None or inst.kind != "option"
                    else unavailable("no contract record for this option")
                ),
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
    return {"rows": rows, "totals": totals, "as_of": None, "net_greeks": net_greeks}


def _net_greeks(
    session: SessionDep,
    items: list[dict[str, Any]],
    names: dict[int, Instrument],
    raws: dict[int, dict[str, Any] | None],
) -> dict[str, Any]:
    """Net delta-adjusted exposure, theta and vega per underlying (Decimal).

    Equity lots count as shares; option lots use model Greeks. Short lots are negative.
    Options without model Greeks, or non-USD options, are listed as excluded: the
    rollup never treats them as zero risk.
    """
    contracts = {
        c.instrument_id: c
        for c in session.scalars(
            select(OptionContract).where(OptionContract.instrument_id.in_(list(raws)))
        )
    }
    lines: list[dict[str, Any]] = []
    excluded: list[str] = []
    labels: set[str] = set()
    for it in items:
        iid = int(it["instrument_id"])
        inst = names.get(iid)
        if inst is None:
            continue
        sign = Decimal(1) if it.get("direction") == "long" else Decimal(-1)
        qty = sign * Decimal(it["quantity"])
        if inst.kind in ("equity", "etf"):
            if it.get("currency") != "USD":
                excluded.append(inst.display_symbol)
                continue
            spot = _underlying_spot(session, iid, dt.datetime.now(_TZ).date())
            if spot is None:
                excluded.append(inst.display_symbol)
                continue
            lines.append(
                {
                    "kind": "equity",
                    "underlying": inst.display_symbol,
                    "spot": Decimal(repr(spot)),
                    "qty": qty,
                }
            )
        elif inst.kind == "option":
            raw, oc = raws.get(iid), contracts.get(iid)
            if raw is None or oc is None or it.get("currency") != "USD":
                excluded.append(inst.display_symbol)
                continue
            und = session.get(Instrument, oc.underlying_instrument_id)
            v = raw["vals"]
            labels.add(raw["label"])
            lines.append(
                {
                    "kind": "option",
                    "underlying": und.display_symbol
                    if und
                    else str(oc.underlying_instrument_id),
                    "spot": Decimal(repr(raw["spot"])),
                    "qty": qty,
                    "mult": Decimal(oc.multiplier),
                    "delta": Decimal(repr(v["delta"])),
                    "theta": Decimal(repr(v["theta"])),
                    "vega": Decimal(repr(v["vega"])),
                }
            )
    return {
        "rows": rollup(lines),
        "models": sorted(labels),
        "excluded": sorted(set(excluded)),
        "note": (
            "delta-adjusted USD exposure at the latest stored close; "
            "theta in USD per day; vega in USD per 1 vol point"
        ),
    }


def _fv_and_levels(
    fair: tuple[Decimal, str] | None,
    level: tuple[Decimal | None, Decimal | None, str] | None,
    last: Any,
) -> tuple[Any, Any, Any, bool]:
    """FV gap, TP, SL and near-SL flag for one row, each unavailable with a reason."""
    last_d = Decimal(last["value"]) if _ok_value(last) else None
    if fair is None:
        fv: Any = unavailable("no engine valuation run stored")
    else:
        gap = fv_gap_pct(fair[0], last_d)
        fv = (
            unavailable("no last price to compare with fair value")
            if gap is None
            else ok_val(
                str(gap.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                "erp_engine",
                fair[1],
            )
        )
    if level is None:
        return fv, None, None, False
    tp, sl, direction = level
    sign = Decimal(1) if direction == "long" else Decimal(-1)
    near = (
        sl is not None
        and last_d is not None
        and last_d > 0
        and sign * (last_d - sl) > 0
        and abs(last_d - sl) / last_d <= Decimal("0.02")
    )

    def lv(x: Decimal | None) -> Any:
        return None if x is None else ok_val(str(x), "pf.orders", None)

    return fv, lv(tp), lv(sl), near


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


CASH_BUCKET = "CASH"


def _pct_val(x: Decimal) -> dict[str, Any]:
    q = x.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return {"status": "ok", "value": str(q), "source": "pf.targets", "as_of": None}


def _target_key(by: str, bucket: str) -> tuple[str, str]:
    """Target key: asset classes are "class"; sectors are "custom" with a prefix."""
    return ("custom", f"{by}:{bucket}") if by == "subgroup" else ("class", bucket)


def _bucket_targets(session: SessionDep, account: str, by: str) -> dict[str, Decimal]:
    """Stored target weights for this view, as percent by bucket."""
    kind = "custom" if by == "subgroup" else "class"
    rows = session.execute(
        text(
            "SELECT t.group_key, t.target_weight FROM pf.targets t "
            "JOIN pf.accounts a ON a.id = t.account_id "
            "WHERE a.name = :acct AND t.group_kind = :k"
        ),
        {"acct": account, "k": kind},
    ).all()
    out: dict[str, Decimal] = {}
    for key, w in rows:
        if by == "subgroup":
            if not key.startswith("subgroup:"):
                continue
            key = key[len("subgroup:") :]
        out[key] = Decimal(w) * 100
    return out


def _cash_usd(session: SessionDep, account: str) -> Decimal | None:
    """Cash from the latest NAV row in USD; a currency with no rate is skipped."""
    row = session.execute(
        text(
            "SELECT n.cash_by_currency, n.as_of_date FROM pf.nav_daily n "
            "JOIN pf.accounts a ON a.id = n.account_id WHERE a.name = :acct "
            "ORDER BY n.as_of_date DESC LIMIT 1"
        ),
        {"acct": account},
    ).first()
    if row is None:
        return None
    total = Decimal(0)
    for ccy, amt in (row[0] or {}).items():
        amount = Decimal(str(amt))
        if ccy == "USD":
            total += amount
            continue
        rate = fx_to_usd(session, ccy, row[1])
        if not isinstance(rate, Err):
            total += amount * rate.value.rate
    return total


class BucketTargetIn(BaseModel):
    bucket: str
    # Percent, 0-100. Null clears the target.
    target_pct: DecimalStr | None = None


@router.put("/allocation/target")
@router.post("/allocation/target")
def set_bucket_target(
    body: BucketTargetIn,
    session: SessionDep,
    account: str = "MAIN",
    by: str = "group",
) -> dict:
    """Set or clear the target % of one allocation bucket (Cash included)."""
    if by not in ALLOC_BY:
        raise HTTPException(422, {"code": "bad_by", "detail": "unknown view"})
    acct = session.scalar(select(Account).where(Account.name == account))
    if acct is None:
        raise not_found(f"account {account}")
    bucket = body.bucket.strip()
    if not bucket:
        raise HTTPException(422, {"code": "bad_bucket", "detail": "bucket required"})
    kind, key = _target_key(by, bucket)
    row = session.scalar(
        select(Target).where(
            Target.account_id == acct.id,
            Target.group_kind == kind,
            Target.group_key == key,
        )
    )
    if body.target_pct is None:
        if row is not None:
            session.delete(row)
            session.commit()
        return {"status": "ok", "bucket": bucket, "target_pct": None}
    pct = dec(body.target_pct)
    if pct < 0 or pct > 100:
        raise HTTPException(
            422, {"code": "bad_weight", "detail": "target must be between 0 and 100"}
        )
    if row is None:
        session.add(
            Target(
                account_id=acct.id,
                group_kind=kind,
                group_key=key,
                target_weight=pct / 100,
            )
        )
    else:
        row.target_weight = pct / 100
    session.commit()
    return {"status": "ok", "bucket": bucket, "target_pct": str(pct)}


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
    cash = _cash_usd(session, account)
    if cash is not None and cash != 0:
        buckets[CASH_BUCKET] = buckets.get(CASH_BUCKET, Decimal(0)) + cash
        members.setdefault(CASH_BUCKET, [])
    targets = _bucket_targets(session, account, by)
    for b in targets:
        buckets.setdefault(b, Decimal(0))
        members.setdefault(b, [])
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
        cur = (value / total * 100) if total else Decimal(0)
        tgt = targets.get(bucket)
        rows.append(
            {
                "bucket": bucket,
                "current_pct": pct_val(value),
                "mv_usd": ok_val(str(value), "marks", None),
                "target_pct": None if tgt is None else _pct_val(tgt),
                "diff_pct": None if tgt is None else _pct_val(cur - tgt),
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


def _expiry_warnings(
    session: SessionDep, items: list[dict[str, Any]], names: dict[int, Instrument]
) -> list[dict[str, Any]]:
    """Held options within 14 DTE that are near the strike (2%) or in the money."""
    today = dt.datetime.now(_TZ).date()
    ids = [
        int(i["instrument_id"])
        for i in items
        if names.get(int(i["instrument_id"]))
        and names[int(i["instrument_id"])].kind == "option"
    ]
    if not ids:
        return []
    contracts = session.scalars(
        select(OptionContract).where(OptionContract.instrument_id.in_(ids))
    )
    rows: list[dict[str, Any]] = []
    for oc in contracts:
        spot = _underlying_spot(session, oc.underlying_instrument_id, today)
        if spot is None:
            continue
        hit = pin_warning(
            Decimal(repr(spot)), Decimal(oc.strike), oc.right, (oc.expiry - today).days
        )
        if hit is None:
            continue
        code, msg = hit
        sym = names[oc.instrument_id].display_symbol
        rows.append(
            {
                "id": f"{code}-{oc.instrument_id}",
                "instrument_id": str(oc.instrument_id),
                "severity": "high" if code == "pin" else "medium",
                "message": f"{sym}: {msg} (spot is the latest stored close)",
                "link": sym,
            }
        )
    return rows


@router.get("/warnings")
def warnings(session: SessionDep, account: str = "MAIN") -> dict:
    ov = overview(session, account)
    items = ov.get("positions", []) if ov.get("status") != "unavailable" else []
    names = _names(session, [int(i["instrument_id"]) for i in items])
    rows = _expiry_warnings(session, items, names)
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
