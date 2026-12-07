"""Take-profit and stop-loss warnings (#148, D21). Warnings only, never execution.

Long: TP hits when the mark is at or above ``tp_price``; SL when at or below
``sl_price``.
Short: the reverse. A level is hit when the current mark is at or beyond it, so a mark
that jumped past the level (a gap, with no print in between) still fires.
``prev_mark`` (optional) is reported as ``crossed_from_prev``: True when the previous
mark was on the safe side of the level, i.e. this check observed the crossing.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from . import RuleResult, unavailable


def _dec(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def evaluate_tp_sl(
    direction: str,
    tp_price: object,
    sl_price: object,
    mark: object,
    prev_mark: object = None,
) -> RuleResult:
    if direction not in ("long", "short"):
        return unavailable(f"unknown direction {direction}")
    tp, sl, now = _dec(tp_price), _dec(sl_price), _dec(mark)
    if now is None:
        return unavailable("no mark")
    if tp is None and sl is None:
        return unavailable("no take-profit or stop-loss level")
    prev = _dec(prev_mark)
    if direction == "long":
        tp_hit = tp is not None and now >= tp
        sl_hit = sl is not None and now <= sl
    else:
        tp_hit = tp is not None and now <= tp
        sl_hit = sl is not None and now >= sl
    if tp_hit and sl_hit:
        return unavailable("take-profit and stop-loss both hit; levels inconsistent")
    if not (tp_hit or sl_hit):
        return RuleResult("ok", None, {"mark": now})
    level, lvl_price = ("tp", tp) if tp_hit else ("sl", sl)
    return RuleResult(
        "hit",
        None,
        {
            "level": level,
            "mark": now,
            "level_price": lvl_price,
            "crossed_from_prev": _safe_side(prev, lvl_price, direction, level),
        },
    )


def _safe_side(
    prev: Decimal | None, level: Decimal | None, direction: str, kind: str
) -> bool | None:
    """True if the previous mark was on the not-yet-hit side of the level."""
    if prev is None or level is None:
        return None
    # not-yet-hit side: long TP below, long SL above; short TP above, short SL below.
    below = (direction == "long") == (kind == "tp")
    return prev < level if below else prev > level
