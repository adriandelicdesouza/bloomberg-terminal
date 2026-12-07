"""TP/SL warning orders (#102, D21). Warnings only: no execution path exists."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from portfolio import orders
from portfolio.ledger import Position
from portfolio.orders import (
    ACTIVE,
    CANCELLED,
    SL_HIT,
    TP_HIT,
    OrderError,
    cancel,
    check,
    create_order,
    evaluate,
    order_from_position,
    resolve_levels,
)

NOW = dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.UTC)


def _price_order(direction: str, tp: str | None, sl: str | None):
    return create_order(
        account="acc",
        instrument="AAPL",
        direction=direction,
        level_basis="price",
        take_profit=None if tp is None else D(tp),
        stop_loss=None if sl is None else D(sl),
    )


# --- no execution surface ---------------------------------------------------------


def test_module_exposes_no_execution_path():
    names = set(dir(orders))
    for forbidden in ("place", "submit", "execute", "route", "send", "fill"):
        assert not any(n.startswith(forbidden) for n in names), forbidden


# --- creation and validation -------------------------------------------------------


def test_new_order_is_active_and_carries_resolved_prices():
    o = _price_order("long", "110", "90")
    assert o.status == ACTIVE
    assert o.tp_price == D("110")
    assert o.sl_price == D("90")
    assert o.last_checked_at is None
    assert o.lot_id is None


def test_lot_link_is_kept():
    o = create_order(
        account="acc",
        instrument="AAPL",
        direction="long",
        level_basis="price",
        take_profit=D("110"),
        lot_id=7,
    )
    assert o.lot_id == 7


def test_needs_at_least_one_level():
    with pytest.raises(OrderError, match="take-profit or a stop-loss"):
        _price_order("long", None, None)


def test_single_level_allowed():
    o = _price_order("long", "110", None)
    assert o.sl_price is None
    assert check(o, D("50")) is None
    assert check(o, D("110")) == TP_HIT


@pytest.mark.parametrize(
    ("direction", "tp", "sl"),
    [
        ("long", "90", "110"),
        ("long", "100", "100"),
        ("short", "110", "90"),
        ("short", "100", "100"),
    ],
)
def test_wrong_ordering_rejected(direction, tp, sl):
    with pytest.raises(OrderError, match="must be"):
        _price_order(direction, tp, sl)


def test_bad_direction_and_basis_rejected():
    with pytest.raises(OrderError, match="direction"):
        create_order(
            account="a",
            instrument="x",
            direction="flat",
            level_basis="price",
            take_profit=D("1"),
        )
    with pytest.raises(OrderError, match="level_basis"):
        create_order(
            account="a",
            instrument="x",
            direction="long",
            level_basis="bps",
            take_profit=D("1"),
        )


@pytest.mark.parametrize("bad", [0, -1, 1.5, "100", None])
def test_levels_must_be_positive_decimal(bad):
    if bad is None:
        pytest.skip("None means no level")
    with pytest.raises(OrderError):
        create_order(
            account="a",
            instrument="x",
            direction="long",
            level_basis="price",
            take_profit=bad,
        )


def test_non_finite_rejected():
    with pytest.raises(OrderError, match="finite"):
        _price_order("long", "NaN", None)


# --- percentage from cost -------------------------------------------------------


def test_pct_long_levels_from_cost():
    o = create_order(
        account="a",
        instrument="x",
        direction="long",
        level_basis="pct_from_cost",
        take_profit=D("10"),
        stop_loss=D("5"),
        avg_cost=D("100"),
    )
    assert o.tp_price == D("110.00000000")
    assert o.sl_price == D("95.00000000")
    assert o.take_profit == D("10") and o.stop_loss == D("5")


def test_pct_short_levels_from_cost_are_mirrored():
    o = create_order(
        account="a",
        instrument="x",
        direction="short",
        level_basis="pct_from_cost",
        take_profit=D("10"),
        stop_loss=D("5"),
        avg_cost=D("100"),
    )
    assert o.tp_price == D("90.00000000")  # profit when price falls
    assert o.sl_price == D("105.00000000")  # loss when price rises


def test_pct_needs_avg_cost():
    with pytest.raises(OrderError, match="average-cost"):
        create_order(
            account="a",
            instrument="x",
            direction="long",
            level_basis="pct_from_cost",
            take_profit=D("10"),
        )


def test_pct_rounds_half_even_to_8dp():
    tp, sl = resolve_levels(
        direction="long",
        level_basis="pct_from_cost",
        take_profit=D("0.000000005"),
        stop_loss=None,
        avg_cost=D("1"),
    )
    # 1 * (1 + 0.00000000005) = 1.00000000005 -> 1.00000000 (half-even)
    assert tp == D("1.00000000")
    assert sl is None


def test_pct_at_or_above_100_on_short_tp_gives_non_positive_price():
    with pytest.raises(OrderError, match="non-positive"):
        create_order(
            account="a",
            instrument="x",
            direction="short",
            level_basis="pct_from_cost",
            take_profit=D("100"),
            avg_cost=D("50"),
        )


def test_order_from_position_uses_direction_and_average_cost():
    pos = Position(
        account="acc",
        instrument="AAPL",
        direction="short",
        quantity=D("10"),
        currency="USD",
        cost_basis=D("1000"),  # net sale proceeds -> avg 100
        cost_basis_usd=D("1000"),
    )
    o = order_from_position(
        pos,
        level_basis="pct_from_cost",
        take_profit=D("10"),
        stop_loss=D("5"),
        lot_id=3,
    )
    assert o.direction == "short"
    assert o.tp_price == D("90.00000000")
    assert o.sl_price == D("105.00000000")
    assert o.lot_id == 3
    assert o.account == "acc" and o.instrument == "AAPL"


def test_order_from_position_price_basis_ignores_cost():
    pos = Position(
        account="acc",
        instrument="AAPL",
        direction="long",
        quantity=D("10"),
        currency="USD",
        cost_basis=D("1000"),
        cost_basis_usd=D("1000"),
    )
    o = order_from_position(
        pos, level_basis="price", take_profit=D("120"), stop_loss=D("95")
    )
    assert o.tp_price == D("120") and o.sl_price == D("95")


# --- check: long ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mark", "expected"),
    [("111", TP_HIT), ("110", TP_HIT), ("100", None), ("90", SL_HIT), ("89", SL_HIT)],
)
def test_check_long(mark, expected):
    o = _price_order("long", "110", "90")
    assert check(o, D(mark)) == expected


def test_check_long_tp_only_and_sl_only():
    assert check(_price_order("long", "110", None), D("89")) is None
    assert check(_price_order("long", None, "90"), D("120")) is None
    assert check(_price_order("long", None, "90"), D("90")) == SL_HIT


# --- check: short -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("mark", "expected"),
    [("89", TP_HIT), ("90", TP_HIT), ("100", None), ("110", SL_HIT), ("111", SL_HIT)],
)
def test_check_short(mark, expected):
    # Short: TP below, SL above.
    o = _price_order("short", "90", "110")
    assert check(o, D(mark)) == expected


def test_check_short_tp_only_and_sl_only():
    assert check(_price_order("short", "90", None), D("120")) is None
    assert check(_price_order("short", "90", None), D("80")) == TP_HIT
    assert check(_price_order("short", None, "110"), D("80")) is None
    assert check(_price_order("short", None, "110"), D("110")) == SL_HIT


def test_check_rejects_bad_mark():
    o = _price_order("long", "110", "90")
    with pytest.raises(OrderError):
        check(o, 100.0)  # type: ignore[arg-type]
    with pytest.raises(OrderError, match="> 0"):
        check(o, D("0"))


def test_check_does_not_change_order():
    o = _price_order("long", "110", "90")
    assert check(o, D("200")) == TP_HIT
    assert o.status == ACTIVE
    assert o.last_checked_at is None


# --- transitions ------------------------------------------------------------------


def test_active_to_tp_hit_long():
    o = evaluate(_price_order("long", "110", "90"), D("115"), NOW)
    assert o.status == TP_HIT
    assert o.last_checked_at == NOW


def test_active_to_sl_hit_long():
    o = evaluate(_price_order("long", "110", "90"), D("85"), NOW)
    assert o.status == SL_HIT


def test_active_to_tp_hit_short():
    o = evaluate(_price_order("short", "90", "110"), D("85"), NOW)
    assert o.status == TP_HIT


def test_active_to_sl_hit_short():
    o = evaluate(_price_order("short", "90", "110"), D("115"), NOW)
    assert o.status == SL_HIT


def test_no_hit_stays_active_and_records_check_time():
    o = evaluate(_price_order("long", "110", "90"), D("100"), NOW)
    assert o.status == ACTIVE
    assert o.last_checked_at == NOW


def test_terminal_tp_hit_does_not_change():
    o = evaluate(_price_order("long", "110", "90"), D("115"), NOW)
    later = dt.datetime(2026, 12, 8, tzinfo=dt.UTC)
    again = evaluate(o, D("50"), later)
    assert again is o
    assert again.status == TP_HIT
    assert again.last_checked_at == NOW


def test_terminal_sl_hit_does_not_change():
    o = evaluate(_price_order("short", "90", "110"), D("120"), NOW)
    assert evaluate(o, D("80"), NOW).status == SL_HIT


def test_cancel_active_order():
    o = cancel(_price_order("long", "110", "90"))
    assert o.status == CANCELLED


def test_cancelled_order_is_terminal():
    o = cancel(_price_order("long", "110", "90"))
    assert evaluate(o, D("200"), NOW).status == CANCELLED
    with pytest.raises(OrderError, match="cannot cancel"):
        cancel(o)


def test_hit_order_cannot_be_cancelled():
    o = evaluate(_price_order("long", "110", "90"), D("115"), NOW)
    with pytest.raises(OrderError, match="cannot cancel"):
        cancel(o)


def test_evaluate_does_not_mutate_input():
    o = _price_order("long", "110", "90")
    evaluate(o, D("115"), NOW)
    assert o.status == ACTIVE
