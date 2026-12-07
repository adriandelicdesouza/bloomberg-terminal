"""Average-cost ledger (#99, D31): YAML fixtures and direct error cases.

PyYAML is not an approved dependency (O15), so the fixtures use a small reader for the
block-mapping / block-list / flow-mapping subset that they are written in.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from portfolio.ledger import (
    Assign,
    Expire,
    LedgerError,
    Split,
    Trade,
    build_ledger,
)

FIXTURE_DIR = Path(__file__).parent / "fixtures"
Q8 = D("0.00000001")


# --- minimal YAML subset reader -------------------------------------------------------


def _scalar(text: str):
    text = text.strip()
    if text == "":
        return None
    if text.startswith("{") and text.endswith("}"):
        out = {}
        inner = text[1:-1].strip()
        if inner:
            for part in inner.split(","):
                key, _, value = part.partition(":")
                out[key.strip()] = _scalar(value)
        return out
    return text


def load_yaml_subset(text: str):
    lines = []
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        lines.append([len(raw) - len(raw.lstrip()), raw.strip()])

    def parse(pos: int, indent: int):
        if lines[pos][1].startswith("- "):
            out = []
            while (
                pos < len(lines)
                and lines[pos][0] == indent
                and lines[pos][1].startswith("- ")
            ):
                content = lines[pos][1][2:]
                if ": " in content and not content.startswith("{"):
                    # "- key: value" starts a mapping, first key at indent + 2.
                    lines[pos] = [indent + 2, content]
                    value, pos = parse(pos, indent + 2)
                    out.append(value)
                elif content.strip() == "":
                    value, pos = parse(pos + 1, lines[pos + 1][0])
                    out.append(value)
                    continue
                else:
                    out.append(_scalar(content))
                    pos += 1
            return out, pos
        out = {}
        while (
            pos < len(lines)
            and lines[pos][0] == indent
            and not lines[pos][1].startswith("- ")
        ):
            key, _, rest = lines[pos][1].partition(":")
            rest = rest.strip()
            pos += 1
            if rest:
                out[key.strip()] = _scalar(rest)
            elif pos < len(lines) and lines[pos][0] > indent:
                out[key.strip()], pos = parse(pos, lines[pos][0])
            else:
                out[key.strip()] = None
        return out, pos

    value, _ = parse(0, lines[0][0])
    return value


# --- fixture -> event conversion ----------------------------------------------------


def _d(value) -> D:
    return D(str(value))


def _event(raw: dict):
    kind = raw["type"]
    eid = int(raw["id"])
    when = date.fromisoformat(raw["date"])
    ccy = raw.get("currency", "USD")
    fx = _d(raw.get("fx", 1))
    if kind == "trade":
        return Trade(
            id=eid,
            account=raw["account"],
            instrument=raw["instrument"],
            side=raw["side"],
            quantity=_d(raw["qty"]),
            price=_d(raw["price"]),
            trade_date=when,
            currency=ccy,
            fx_to_usd=fx,
            fees=_d(raw.get("fees", 0)),
            multiplier=_d(raw.get("mult", 1)),
            corrects_id=int(raw["corrects"]) if "corrects" in raw else None,
        )
    if kind == "expire":
        return Expire(
            eid,
            raw["account"],
            raw["instrument"],
            _d(raw["qty"]),
            when,
            ccy,
            fx,
            _d(raw.get("mult", 1)),
        )
    if kind == "assign":
        return Assign(
            eid,
            raw["account"],
            raw["option"],
            raw["underlying"],
            raw["right"],
            _d(raw["qty"]),
            _d(raw["strike"]),
            when,
            ccy,
            fx,
            _d(raw.get("mult", 100)),
        )
    if kind == "split":
        return Split(eid, raw["instrument"], _d(raw["ratio"]), when)
    raise AssertionError(f"unknown fixture event type {kind!r}")


def _q(value: D) -> D:
    return value.quantize(Q8)


def _check(result, expect: dict) -> None:
    if "positions_count" in expect:
        assert len(result.positions) == int(expect["positions_count"])
    if "positions" in expect:
        got = {(p.account, p.instrument): p for p in result.positions}
        assert len(got) == len(expect["positions"]), f"positions: {sorted(got)}"
        for want in expect["positions"]:
            pos = got[(want["account"], want["instrument"])]
            assert pos.direction == want["direction"]
            assert _q(pos.quantity) == _q(_d(want["qty"]))
            assert _q(pos.cost_basis) == _q(_d(want["cost_basis"]))
            if "cost_basis_usd" in want:
                assert _q(pos.cost_basis_usd) == _q(_d(want["cost_basis_usd"]))
            if "avg_cost" in want:
                assert _q(pos.avg_cost) == _q(_d(want["avg_cost"]))
            if "avg_cost_usd" in want:
                assert _q(pos.avg_cost_usd) == _q(_d(want["avg_cost_usd"]))
    if "realized" in expect:
        per_event: dict[int, D] = {}
        for r in result.realizations:
            per_event[r.event_id] = per_event.get(r.event_id, D(0)) + r.realized
        assert {k: _q(v) for k, v in per_event.items()} == {
            int(k): _q(_d(v)) for k, v in expect["realized"].items()
        }
    if "realized_usd" in expect:
        per_event = {}
        for r in result.realizations:
            per_event[r.event_id] = per_event.get(r.event_id, D(0)) + r.realized_usd
        assert {k: _q(v) for k, v in per_event.items()} == {
            int(k): _q(_d(v)) for k, v in expect["realized_usd"].items()
        }
    if "realized_native" in expect:
        assert result.realized_native == {
            k: _q(_d(v)) for k, v in expect["realized_native"].items()
        }
    if "realized_usd_total" in expect:
        assert _q(result.realized_usd) == _q(_d(expect["realized_usd_total"]))
    if "lots" in expect:
        got_lots = {lot.trade_id: lot for lot in result.lots}
        assert sorted(got_lots) == sorted(int(k) for k in expect["lots"])
        for lot_id, want in expect["lots"].items():
            lot = got_lots[int(lot_id)]
            assert _q(lot.open_quantity) == _q(_d(want["open"]))
            assert _q(lot.closed_quantity) == _q(_d(want["closed"]))


def _cases():
    for path in sorted(FIXTURE_DIR.glob("*.yaml")):
        for case in load_yaml_subset(path.read_text()):
            yield pytest.param(case, id=f"{path.stem}:{case['name']}")


@pytest.mark.parametrize("case", list(_cases()))
def test_fixture(case: dict) -> None:
    events = [_event(raw) for raw in case["events"]]
    result = build_ledger(events)
    _check(result, case["expect"])


# --- direct error and correction cases ----------------------------------------


def _buy(eid, qty, price, day="2026-01-05", **kw):
    return Trade(
        eid, "A", "AAPL", "buy", D(qty), D(price), date.fromisoformat(day), **kw
    )


def _sell(eid, qty, price, day="2026-02-01", **kw):
    return Trade(
        eid, "A", "AAPL", "sell", D(qty), D(price), date.fromisoformat(day), **kw
    )


def test_sell_more_than_open_is_rejected() -> None:
    with pytest.raises(LedgerError, match="only 10 open"):
        build_ledger([_buy(1, 10, 100), _sell(2, 11, 100)])


def test_sell_without_position_is_rejected() -> None:
    with pytest.raises(LedgerError, match="needs a long position"):
        build_ledger([_sell(1, 1, 100)])


def test_buy_on_short_position_is_rejected() -> None:
    short = Trade(
        1, "A", "AAPL", "sell_short", D(5), D(100), date.fromisoformat("2026-01-05")
    )
    with pytest.raises(LedgerError, match="use buy_to_cover"):
        build_ledger([short, _buy(2, 1, 100)])


def test_flip_in_one_trade_is_rejected() -> None:
    with pytest.raises(LedgerError, match="split a flip"):
        build_ledger([_buy(1, 5, 100), _sell(2, 8, 100)])


def test_currency_must_match_position() -> None:
    with pytest.raises(LedgerError, match="currency changed"):
        build_ledger(
            [_buy(1, 5, 100), _sell(2, 1, 100, currency="CAD", fx_to_usd=D("0.7"))]
        )


def test_reversal_cancels_original() -> None:
    orig = _buy(1, 10, 200, day="2026-01-06")
    rev = Trade(
        2,
        "A",
        "AAPL",
        "sell",
        D(10),
        D(200),
        date.fromisoformat("2026-01-07"),
        corrects_id=1,
    )
    result = build_ledger([_buy(0, 10, 100), orig, rev])
    assert [(p.quantity, p.cost_basis) for p in result.positions] == [(D(10), D(1000))]


def test_reversal_must_mirror_original() -> None:
    orig = _buy(1, 10, 200)
    rev = Trade(
        2,
        "A",
        "AAPL",
        "sell",
        D(9),
        D(200),
        date.fromisoformat("2026-01-07"),
        corrects_id=1,
    )
    with pytest.raises(LedgerError, match="not the mirror"):
        build_ledger([orig, rev])


def test_reversal_cannot_be_corrected_again() -> None:
    orig = _buy(1, 10, 200)
    rev = Trade(
        2,
        "A",
        "AAPL",
        "sell",
        D(10),
        D(200),
        date.fromisoformat("2026-01-07"),
        corrects_id=1,
    )
    again = Trade(
        3,
        "A",
        "AAPL",
        "buy",
        D(10),
        D(200),
        date.fromisoformat("2026-01-08"),
        corrects_id=2,
    )
    with pytest.raises(LedgerError, match="reversing trade"):
        build_ledger([orig, rev, again])


def test_duplicate_ids_rejected() -> None:
    with pytest.raises(LedgerError, match="unique"):
        build_ledger([_buy(1, 1, 1), _buy(1, 1, 1)])
