"""Setup engine: an unfilled FVG and an order block that forms inside it trigger a trade in the same direction.

The position is held until a reversal (opposite break of structure), invalidation (a close through the order block),
or max_hold_bars. One position at a time; setups that arrive while in a trade are counted but not taken.
Every decision at bar t uses bars up to and including t.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from forex.research.fvg_mc import signals as S


def prev_fxday_levels(df: pd.DataFrame):
    """High and low of the previous FX day for each bar. FX days run 17:00 New York to 17:00 New York.

    Causal: during an FX day, the previous FX day is already complete.
    """
    ny = df.index.tz_convert("America/New_York") - pd.Timedelta(hours=17)
    day = pd.Series(ny.normalize().tz_localize(None), index=df.index)
    g = (
        pd.DataFrame(
            {
                "h": df["high"].to_numpy(float),
                "l": df["low"].to_numpy(float),
                "d": day.to_numpy(),
            }
        )
        .groupby("d")
        .agg(h=("h", "max"), l=("l", "min"))
    )
    prev = g.shift(1)
    return day.map(prev["h"]).to_numpy(float), day.map(prev["l"]).to_numpy(float)


def breaks_level(g: dict, cl, pdh, pdl) -> bool:
    """The FVG formed on a close beyond the previous FX day's high (bullish) or low (bearish)."""
    t = g["born"]
    return bool(cl[t] > pdh[t]) if g["dir"] > 0 else bool(cl[t] < pdl[t])


def run(df: pd.DataFrame, cfg: dict) -> dict:
    hi, lo, op, cl = (df[c].to_numpy(float) for c in ("high", "low", "open", "close"))
    lc = np.log(cl)
    a = S.atr(df, cfg["atr_len"]).to_numpy(float)
    n, min_atr = cfg["bos_lookback"], cfg["fvg_min_atr"]
    exit_n = cfg.get(
        "exit_bos_lookback", n
    )  # stage 2 exits on a shorter break of structure
    pdh, pdl = prev_fxday_levels(df) if cfg.get("prev_day_breakout") else (None, None)
    ofrac = cfg.get(
        "ob_overlap_frac", 0.0
    )  # share of the order block that must overlap the FVG
    inv_on = cfg.get("exit_on_invalidation", True)
    gap_life, ob_life = cfg["fvg_lookback"], cfg["ob_lifetime"]
    max_hold, cost = cfg["max_hold_bars"], cfg["cost_bps"] / 1e4

    fvgs, obs, seen = [], [], set()
    trades, trig_log, pos = [], [], None
    skipped = nid = 0

    for t in range(2, len(df)):
        if pos is not None:
            d = pos["dir"]
            bos = t >= exit_n and (
                (d > 0 and cl[t] < lo[t - exit_n : t].min())
                or (d < 0 and cl[t] > hi[t - exit_n : t].max())
            )
            inval = inv_on and (
                (d > 0 and cl[t] < pos["edge"]) or (d < 0 and cl[t] > pos["edge"])
            )
            if bos:
                reason = "bos_reversal"
            elif inval:
                reason = "ob_invalidated"
            elif t - pos["t_in"] >= max_hold:
                reason = "max_hold"
            else:
                reason = None
            if reason:
                trades.append(
                    {
                        "dir": d,
                        "t_in": pos["t_in"],
                        "t_out": t,
                        "ret": float(d * (lc[t] - pos["lc_in"]) - cost),
                        "reason": reason,
                        "fvg_id": pos["fvg"],
                        "fvg_size": pos["fvg_size"],
                        "ob_size": pos["ob_size"],
                        "ob_born": pos["ob_born"],
                        "fvg_born": pos["fvg_born"],
                    }
                )
                pos = None

        fvgs = [
            g
            for g in fvgs
            if t - g["born"] <= gap_life
            and not (
                (g["dir"] > 0 and lo[t] <= g["bot"])
                or (g["dir"] < 0 and hi[t] >= g["top"])
            )
        ]
        if np.isfinite(a[t]):
            if lo[t] > hi[t - 2] and lo[t] - hi[t - 2] >= min_atr * a[t]:
                fvgs.append(
                    {"dir": 1, "bot": hi[t - 2], "top": lo[t], "born": t, "id": nid}
                )
                nid += 1
            elif hi[t] < lo[t - 2] and lo[t - 2] - hi[t] >= min_atr * a[t]:
                fvgs.append(
                    {"dir": -1, "bot": hi[t], "top": lo[t - 2], "born": t, "id": nid}
                )
                nid += 1

        if t >= n:
            if cl[t] > hi[t - n : t].max():
                c = next(
                    (t - i for i in range(1, n + 1) if cl[t - i] < op[t - i]), None
                )
                if c is not None:
                    obs.append(
                        {"dir": 1, "bot": lo[c], "top": hi[c], "born": t, "id": nid}
                    )
                    nid += 1
            elif cl[t] < lo[t - n : t].min():
                c = next(
                    (t - i for i in range(1, n + 1) if cl[t - i] > op[t - i]), None
                )
                if c is not None:
                    obs.append(
                        {"dir": -1, "bot": lo[c], "top": hi[c], "born": t, "id": nid}
                    )
                    nid += 1
        obs = [
            b
            for b in obs
            if t - b["born"] <= ob_life
            and not (
                (b["dir"] > 0 and cl[t] < b["bot"])
                or (b["dir"] < 0 and cl[t] > b["top"])
            )
        ]

        trig = []
        for g in fvgs:
            for b in obs:
                if (
                    b["dir"] == g["dir"]
                    and b["born"] >= g["born"]
                    and b["top"] >= g["bot"]
                    and b["bot"] <= g["top"]
                    and min(b["top"], g["top"]) - max(b["bot"], g["bot"])
                    >= ofrac * max(b["top"] - b["bot"], 1e-12)
                    and (pdh is None or breaks_level(g, cl, pdh, pdl))
                ):
                    key = (g["id"], b["id"])
                    if key not in seen:
                        seen.add(key)
                        trig.append((g, b))
        if trig:
            trig_log.append({"t": t, "dir": trig[0][0]["dir"], "n": len(trig)})
            if pos is None:
                g, b = trig[0]
                d_in = (
                    -g["dir"] if cfg.get("invert_entries") else g["dir"]
                )  # stage 4 takes the opposite side
                pos = {
                    "dir": d_in,
                    "t_in": t,
                    "lc_in": lc[t],
                    "edge": b["bot"] if d_in > 0 else b["top"],
                    "fvg": g["id"],
                    "fvg_size": g["top"] - g["bot"],
                    "ob_size": b["top"] - b["bot"],
                    "ob_born": b["born"],
                    "fvg_born": g["born"],
                }
            else:
                skipped += len(trig)

    return {
        "trades": trades,
        "trig_log": trig_log,
        "skipped_in_position": skipped,
        "open": pos,
    }
