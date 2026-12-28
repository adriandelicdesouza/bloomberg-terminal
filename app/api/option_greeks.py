"""Model-computed option Greeks, net Greek rollup and expiry pin-risk (#745).

The chain snapshot stores no Greeks, so they are computed from ``options_platform``:
American contracts on a CRR tree (``model_crr``), European ones in closed form
(``model_bsm``). Inputs are the snapshot IV (or newest fitted ``vol_surfaces`` slice),
the latest underlying close and the stored ``UST_PAR`` curve. Every value keeps its
source and as-of. Pricing gives per-share floats; the exposure rollup is Decimal.
"""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from typing import Any

from options_platform.domain import ExerciseStyle, OptionType
from options_platform.pricing.binomial import crr_price
from options_platform.pricing.bsm import bsm_greeks
from options_platform.pricing.greeks import fd_greeks
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.db.models_market import VolSurface
from app.api.option_marks import MIN_IV, _rate_for, _underlying_spot
from app.api.slice_iv import nearest_slice, slice_iv
from app.api.val import ok_val, unavailable_val

PIN_DTE = 14
PIN_BAND = Decimal("0.02")
_Q8 = Decimal("0.00000001")
_Q2 = Decimal("0.01")


def _d(x: float) -> Decimal:
    return Decimal(repr(float(x))).quantize(_Q8)


def model_greeks(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    right: str,
    style: str,
) -> tuple[str, dict[str, float]] | None:
    """(model label, per-share delta/gamma/theta_day/vega_1pct) or None if invalid."""
    if spot <= 0 or strike <= 0 or t <= 0 or vol <= 0:
        return None
    otype = OptionType.CALL if right == "C" else OptionType.PUT
    try:
        if style == "American":

            def price(s: float, tt: float, r: float, v: float) -> float:
                return crr_price(s, strike, tt, r, v, otype, ExerciseStyle.AMERICAN)

            g = fd_greeks(price, spot, t, rate, vol)
            label = "model_crr"
        else:
            g = bsm_greeks(spot, strike, t, rate, vol, otype)
            label = "model_bsm"
    except ValueError:
        return None
    vals = {
        "delta": g.delta,
        "gamma": g.gamma,
        "theta": g.theta / 365.0,  # per calendar day
        "vega": g.vega * 0.01,  # per 1 vol point
    }
    if not all(math.isfinite(v) for v in vals.values()):
        return None
    return label, vals


def _surface_iv(
    session: Session,
    underlying_id: int,
    strike: float,
    spot: float,
    t: float,
    rate: float,
) -> tuple[float, str] | None:
    surf = session.scalar(
        select(VolSurface)
        .where(VolSurface.underlying_id == underlying_id)
        .order_by(VolSurface.as_of_ts.desc())
        .limit(1)
    )
    if surf is None:
        return None
    sl = nearest_slice(list((surf.params or {}).get("slices", [])), t)
    if sl is None:
        return None
    k = math.log(strike / (spot * math.exp(rate * t)))
    iv = slice_iv(sl, k, t)
    if iv is None or iv < MIN_IV:
        return None
    return iv, f"vol_surfaces {surf.model} {surf.as_of_ts.isoformat()}"


def greeks_for_contract(
    session: Session, oc: Any, snap: Any, today: dt.date
) -> dict[str, Any]:
    """Per-contract model Greeks as ok/unavailable values (delta..vega + meta)."""

    def none(reason: str) -> dict[str, Any]:
        u = unavailable_val(reason)
        return {k: u for k in ("delta", "gamma", "theta", "vega")} | {"_raw": None}

    t = (oc.expiry - today).days / 365.0
    if t <= 0:
        return none("contract expires today or has expired")
    spot_row = _underlying_spot(session, oc.underlying_instrument_id, today)
    if spot_row is None:
        return none("no stored price for the underlying")
    spot = spot_row
    rate = _rate_for(session, today, t)
    strike = float(oc.strike)
    iv_src = None
    iv = None
    if snap is not None and snap.iv_vendor is not None and snap.iv_vendor >= MIN_IV:
        iv, iv_src = float(snap.iv_vendor), "chain snapshot IV"
    else:
        fit = _surface_iv(session, oc.underlying_instrument_id, strike, spot, t, rate)
        if fit is not None:
            iv, iv_src = fit
    if iv is None:
        return none("no usable implied vol (snapshot or fitted surface)")
    res = model_greeks(spot, strike, t, rate, iv, oc.right, oc.style)
    if res is None:
        return none("model could not price this contract")
    label, vals = res
    src = f"{label}; {iv_src}; spot=close, UST_PAR rate"
    as_of = today.isoformat()
    out: dict[str, Any] = {
        k: {**ok_val(str(_d(v)), src, as_of), "model": label} for k, v in vals.items()
    }
    out["_raw"] = {"spot": spot, "vals": vals, "label": label}
    return out


def rollup(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Net Greeks per underlying from signed lines, all Decimal.

    A line: underlying (str), spot (Decimal), shares (signed equity shares, Decimal),
    or option: qty (signed contracts), mult, and per-share delta/theta/vega (Decimal).
    """
    by: dict[str, dict[str, Decimal]] = {}
    for ln in lines:
        a = by.setdefault(
            ln["underlying"],
            {
                "spot": ln["spot"],
                "shares": Decimal(0),
                "theta": Decimal(0),
                "vega": Decimal(0),
            },
        )
        if ln["kind"] == "equity":
            a["shares"] += ln["qty"]
        else:
            n = ln["qty"] * ln["mult"]
            a["shares"] += n * ln["delta"]
            a["theta"] += n * ln["theta"]
            a["vega"] += n * ln["vega"]
    return [
        {
            "underlying": u,
            "delta_shares": str(a["shares"].quantize(_Q2)),
            "delta_usd": str((a["shares"] * a["spot"]).quantize(_Q2)),
            "theta_usd_day": str(a["theta"].quantize(_Q2)),
            "vega_usd_per_vol_pt": str(a["vega"].quantize(_Q2)),
        }
        for u, a in sorted(by.items())
    ]


def pin_warning(
    spot: Decimal, strike: Decimal, right: str, dte: int
) -> tuple[str, str] | None:
    """(code, text) when within PIN_DTE days and near the strike or in the money."""
    if dte < 0 or dte > PIN_DTE:
        return None
    dist = abs(spot - strike) / strike
    itm = spot > strike if right == "C" else spot < strike
    if dist <= PIN_BAND:
        return "pin", f"pin risk: spot within {dist * 100:.1f}% of strike, {dte} DTE"
    if itm:
        return "itm", f"in the money with {dte} DTE: assignment/exercise risk"
    return None
