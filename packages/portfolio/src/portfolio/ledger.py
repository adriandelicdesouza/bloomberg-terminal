"""Average-cost trade ledger (D31, issue #99).

Pure Decimal arithmetic, no I/O. Realised P&L and cost basis use average cost,
the Canadian adjusted cost base. Lots are kept as one record per opening trade,
so the lot detail stays available, but the cost basis of a position is one pool.
FIFO is not used.

Model:

- A position is keyed by (account, instrument). It is long or short, never both.
- Long: the pool holds the cost basis (notional + fees, in native currency).
  Short: the pool holds the net sale proceeds (notional - fees).
- A closing trade removes cost from the pool at the average cost per unit, and
  realises the difference against the closing proceeds (long) or the closing
  cost (short). Fees on a closing trade reduce the realised amount.
- USD cost uses the FX rate of the opening trade. Realised USD uses the FX rate
  of the closing trade.
- Splits scale quantities and lots and leave the pool cost unchanged.
- Option expiry closes the option position at zero. Option assignment or
  exercise closes the option without realising it. Its premium moves into the
  cash flow of the underlying leg, which trades at the strike. This is the
  usual tax treatment.
- Cash: every non-voided trade produces one cash flow (fees included), assignment
  produces the strike leg, and a cash dividend pays the position held at the ex-date
  (negative for a short). Expiry produces no cash. Stock dividends add shares and,
  with a declared value, add that value to the pool cost (a short's cost is
  reduced). They create a lot with no cash flow.
- Corrections: a reversing trade (`corrects_id` = the original trade, with the
  mirror side and the same economics) cancels the original. Both rows stay in
  the input. Replay skips both, so the corrected history is what the view shows.

Only the lot-level closure allocation is pro rata. Under average cost every
lot of a position has the same average cost, so the realised P&L per lot is
the pool realised amount split by quantity.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from portfolio.cash import CashFlow

Q8 = Decimal("0.00000001")
ZERO = Decimal(0)
ONE = Decimal(1)

TRADE_SIDES = ("buy", "sell", "sell_short", "buy_to_cover")
MIRROR = {
    "buy": "sell",
    "sell": "buy",
    "sell_short": "buy_to_cover",
    "buy_to_cover": "sell_short",
}


class LedgerError(ValueError):
    """An event cannot be applied to the current position."""


def _q(value: Decimal) -> Decimal:
    return value.quantize(Q8, rounding=ROUND_HALF_EVEN)


@dataclass(frozen=True)
class Trade:
    """A buy, sell, sell_short or buy_to_cover. `corrects_id` marks a reversal."""

    id: int
    account: str
    instrument: str
    side: str
    quantity: Decimal
    price: Decimal
    trade_date: date
    currency: str = "USD"
    fx_to_usd: Decimal = ONE
    fees: Decimal = ZERO
    multiplier: Decimal = ONE
    corrects_id: int | None = None
    cash_kind: str = "trade"  # "trade" or "option_premium"

    def __post_init__(self) -> None:
        if self.cash_kind not in ("trade", "option_premium"):
            raise LedgerError(f"trade {self.id}: bad cash kind {self.cash_kind!r}")
        if self.side not in TRADE_SIDES:
            raise LedgerError(f"trade {self.id}: bad side {self.side!r}")
        if self.quantity <= 0:
            raise LedgerError(f"trade {self.id}: quantity must be positive")
        if self.price < 0 or self.fees < 0 or self.multiplier <= 0:
            raise LedgerError(
                f"trade {self.id}: negative price or fees, or bad multiplier"
            )
        if self.fx_to_usd <= 0 or (self.currency == "USD" and self.fx_to_usd != 1):
            raise LedgerError(f"trade {self.id}: bad FX rate for {self.currency}")
        if self.corrects_id == self.id:
            raise LedgerError(f"trade {self.id}: cannot correct itself")


@dataclass(frozen=True)
class Expire:
    """An option position expires worthless (closes the whole quantity given)."""

    id: int
    account: str
    instrument: str
    quantity: Decimal
    trade_date: date
    currency: str = "USD"
    fx_to_usd: Decimal = ONE
    multiplier: Decimal = ONE


@dataclass(frozen=True)
class Assign:
    """Assignment of a short option, or exercise of a long option.

    `quantity` is in contracts. The underlying leg is `quantity * multiplier`
    shares at `strike`.
    """

    id: int
    account: str
    option: str
    underlying: str
    right: str  # "call" or "put"
    quantity: Decimal
    strike: Decimal
    trade_date: date
    currency: str = "USD"
    fx_to_usd: Decimal = ONE
    multiplier: Decimal = Decimal(100)


@dataclass(frozen=True)
class Split:
    """Share split. `ratio` = new shares per old (0.5 is a 1-for-2 reverse)."""

    id: int
    instrument: str
    ratio: Decimal
    trade_date: date


@dataclass(frozen=True)
class CashDividend:
    """Cash dividend per share. `trade_date` is the ex-date (sets the holding)."""

    id: int
    instrument: str
    amount: Decimal
    trade_date: date
    currency: str = "USD"
    pay_date: date | None = None


@dataclass(frozen=True)
class ReturnOfCapital:
    """Return of capital per share (Canadian ACB, D31).

    `amount` is per share, in `currency`. `trade_date` is the ex-date. For a
    long position the amount reduces the average cost basis. Any part above
    the remaining basis is a realised gain, and the basis goes to zero. A short
    position receives no basis change: it owes the distribution in cash.
    """

    id: int
    instrument: str
    amount: Decimal
    trade_date: date
    currency: str = "USD"
    pay_date: date | None = None
    fx_to_usd: Decimal = ONE


@dataclass(frozen=True)
class StockDividend:
    """Stock dividend. `ratio` = new shares per share held (0.1 is 10%).

    `value_per_share` is the declared value of each new share, in `currency`.
    None or zero adds shares with no cost. `fx_to_usd` is its rate on the
    ex-date. The `corporate_actions.amount` column holds the declared value.
    """

    id: int
    instrument: str
    ratio: Decimal
    trade_date: date
    value_per_share: Decimal | None = None
    currency: str = "USD"
    fx_to_usd: Decimal = ONE


Event = Trade | Expire | Assign | Split | CashDividend | ReturnOfCapital | StockDividend


@dataclass
class _Lot:
    trade_id: int
    account: str
    instrument: str
    direction: str
    opened: date
    open_quantity: Decimal
    closed_quantity: Decimal
    cost_per_unit: Decimal
    cost_per_unit_usd: Decimal

    @property
    def remaining(self) -> Decimal:
        return self.open_quantity - self.closed_quantity


@dataclass
class _Pool:
    account: str
    instrument: str
    direction: str | None = None
    quantity: Decimal = ZERO
    cost: Decimal = ZERO
    cost_usd: Decimal = ZERO
    currency: str | None = None
    lots: list[_Lot] = field(default_factory=list)


@dataclass(frozen=True)
class Realization:
    """Realised P&L of one closing event on one instrument."""

    event_id: int
    account: str
    instrument: str
    trade_date: date
    quantity: Decimal
    currency: str
    realized: Decimal
    realized_usd: Decimal


@dataclass(frozen=True)
class LotClosure:
    event_id: int
    lot_trade_id: int
    quantity: Decimal
    realized: Decimal
    realized_usd: Decimal


@dataclass(frozen=True)
class LotView:
    trade_id: int
    account: str
    instrument: str
    direction: str
    opened: date
    open_quantity: Decimal
    closed_quantity: Decimal
    cost_per_unit: Decimal


@dataclass(frozen=True)
class Position:
    """An open position. For a short, `cost_basis` is net sale proceeds."""

    account: str
    instrument: str
    direction: str
    quantity: Decimal
    currency: str
    cost_basis: Decimal
    cost_basis_usd: Decimal

    @property
    def avg_cost(self) -> Decimal:
        return _q(self.cost_basis / self.quantity)

    @property
    def avg_cost_usd(self) -> Decimal:
        return _q(self.cost_basis_usd / self.quantity)


@dataclass(frozen=True)
class LedgerResult:
    positions: list[Position]
    lots: list[LotView]
    realizations: list[Realization]
    lot_closures: list[LotClosure]
    realized_native: dict[str, Decimal]
    realized_usd: Decimal
    cash_flows: list[CashFlow] = field(default_factory=list)


def find_voided(events: Iterable[Event]) -> set[int]:
    """Ids of trades cancelled by a reversal (the original and the reversal)."""
    trades = {e.id: e for e in events if isinstance(e, Trade)}
    voided: set[int] = set()
    corrected: set[int] = set()
    for e in events:
        if not isinstance(e, Trade) or e.corrects_id is None:
            continue
        orig = trades.get(e.corrects_id)
        if orig is None:
            raise LedgerError(f"trade {e.id} corrects unknown trade {e.corrects_id}")
        if orig.corrects_id is not None:
            raise LedgerError(f"trade {e.id} cannot correct reversing trade {orig.id}")
        if orig.id in corrected:
            raise LedgerError(f"trade {orig.id} is already corrected")
        same = (
            e.side == MIRROR[orig.side]
            and e.account == orig.account
            and e.instrument == orig.instrument
            and e.quantity == orig.quantity
            and e.price == orig.price
            and e.fees == orig.fees
            and e.multiplier == orig.multiplier
            and e.currency == orig.currency
            and e.fx_to_usd == orig.fx_to_usd
        )
        if not same:
            raise LedgerError(f"trade {e.id} is not the mirror of trade {orig.id}")
        corrected.add(orig.id)
        voided.update((orig.id, e.id))
    return voided


def build_ledger(events: Iterable[Event]) -> LedgerResult:
    """Apply events in trade-date order (stable on input order); return the view."""
    events = list(events)
    ids = [e.id for e in events]
    if len(set(ids)) != len(ids):
        raise LedgerError("event ids must be unique")
    with localcontext() as ctx:
        ctx.prec = 50
        return _Engine().run(events)


class _Engine:
    def __init__(self) -> None:
        self.pools: dict[tuple[str, str], _Pool] = {}
        self.realizations: list[Realization] = []
        self.lot_closures: list[LotClosure] = []
        self.cash: list[CashFlow] = []

    def run(self, events: list[Event]) -> LedgerResult:
        voided = find_voided(events)
        ordered = sorted(
            (e for e in events if not (isinstance(e, Trade) and e.id in voided)),
            key=lambda e: e.trade_date,
        )
        # sorted() is stable, so same-day events keep their input order.
        for e in ordered:
            self._apply(e)
        return self._result()

    # --- dispatch -------------------------------------------------------

    def _apply(self, e: Event) -> None:
        if isinstance(e, Trade):
            self._trade(
                e.id,
                e.account,
                e.instrument,
                e.side,
                e.quantity,
                e.price,
                e.fees,
                e.multiplier,
                e.currency,
                e.fx_to_usd,
                e.trade_date,
                cash_kind=e.cash_kind,
            )
        elif isinstance(e, Expire):
            pool = self._existing(e.account, e.instrument, e.id)
            side = "sell" if pool.direction == "long" else "buy_to_cover"
            self._trade(
                e.id,
                e.account,
                e.instrument,
                side,
                e.quantity,
                ZERO,
                ZERO,
                e.multiplier,
                e.currency,
                e.fx_to_usd,
                e.trade_date,
            )
        elif isinstance(e, Assign):
            self._assign(e)
        elif isinstance(e, Split):
            self._split(e)
        elif isinstance(e, CashDividend):
            self._cash_dividend(e)
        elif isinstance(e, ReturnOfCapital):
            self._return_of_capital(e)
        elif isinstance(e, StockDividend):
            self._stock_dividend(e)
        else:  # pragma: no cover
            raise LedgerError(f"unknown event {e!r}")

    def _assign(self, e: Assign) -> None:
        opt = self._existing(e.account, e.option, e.id)
        option_long = opt.direction == "long"
        premium = opt.cost
        # The option closes unrealised. Its premium moves into the underlying leg.
        self._close(
            e.id,
            opt,
            e.quantity,
            ZERO,
            ZERO,
            ONE,
            e.fx_to_usd,
            e.trade_date,
            realize=False,
            currency=e.currency,
        )
        leg_buy = (e.right == "call") if option_long else (e.right == "put")
        adjust = premium if leg_buy == option_long else -premium
        und = self.pools.get((e.account, e.underlying))
        und_dir = und.direction if und else None
        if leg_buy:
            side = "buy_to_cover" if und_dir == "short" else "buy"
        else:
            side = "sell" if und_dir == "long" else "sell_short"
        self._trade(
            e.id,
            e.account,
            e.underlying,
            side,
            e.quantity * e.multiplier,
            e.strike,
            ZERO,
            ONE,
            e.currency,
            e.fx_to_usd,
            e.trade_date,
            adjust=adjust,
            cash_kind="assignment",
        )

    def _split(self, e: Split) -> None:
        if e.ratio <= 0:
            raise LedgerError(f"split {e.id}: ratio must be positive")
        for pool in self.pools.values():
            if pool.instrument != e.instrument or pool.direction is None:
                continue
            pool.quantity *= e.ratio
            for lot in pool.lots:
                lot.open_quantity *= e.ratio
                lot.closed_quantity *= e.ratio
                lot.cost_per_unit /= e.ratio
                lot.cost_per_unit_usd /= e.ratio

    def _cash_dividend(self, e: CashDividend) -> None:
        if e.amount < 0:
            raise LedgerError(f"dividend {e.id}: amount must not be negative")
        for pool in self.pools.values():
            if pool.instrument != e.instrument or pool.direction is None:
                continue
            if pool.currency != e.currency:
                raise LedgerError(f"event {e.id}: currency changed for {e.instrument}")
            sign = ONE if pool.direction == "long" else -ONE
            amount = _q(sign * pool.quantity * e.amount)
            if amount != ZERO:
                self.cash.append(
                    CashFlow(
                        pool.account,
                        pool.currency,
                        amount,
                        "dividend",
                        e.pay_date or e.trade_date,
                        corporate_action_id=e.id,
                    )
                )

    def _return_of_capital(self, e: ReturnOfCapital) -> None:
        if e.amount < 0 or e.fx_to_usd <= 0:
            raise LedgerError(f"return of capital {e.id}: bad amount or FX rate")
        for pool in self.pools.values():
            if pool.instrument != e.instrument or pool.direction is None:
                continue
            if pool.currency != e.currency:
                raise LedgerError(f"event {e.id}: currency changed for {e.instrument}")
            distribution = _q(e.amount * pool.quantity)
            distribution_usd = _q(distribution * e.fx_to_usd)
            if pool.direction == "short":
                # The short owes the distribution. Its proceeds basis is unchanged.
                self.cash.append(
                    CashFlow(
                        pool.account,
                        pool.currency,
                        _q(-distribution),
                        "dividend",
                        e.pay_date or e.trade_date,
                        corporate_action_id=e.id,
                    )
                )
                continue
            # Long: reduce ACB; the part above the basis is a realised gain.
            removed = min(distribution, pool.cost)
            removed_usd = min(distribution_usd, pool.cost_usd)
            excess = distribution - removed
            excess_usd = distribution_usd - removed_usd
            realized_q, realized_usd_q = _q(excess), _q(excess_usd)
            if removed > ZERO:
                per_unit = removed / pool.quantity
                per_unit_usd = removed_usd / pool.quantity
                for lot in pool.lots:
                    lot.cost_per_unit = max(ZERO, lot.cost_per_unit - per_unit)
                    lot.cost_per_unit_usd = max(
                        ZERO, lot.cost_per_unit_usd - per_unit_usd
                    )
            pool.cost -= removed
            pool.cost_usd -= removed_usd
            if pool.cost == ZERO:
                pool.cost_usd = ZERO
            self.cash.append(
                CashFlow(
                    pool.account,
                    pool.currency,
                    _q(distribution),
                    "dividend",
                    e.pay_date or e.trade_date,
                    corporate_action_id=e.id,
                )
            )
            self.realizations.append(
                Realization(
                    e.id,
                    pool.account,
                    pool.instrument,
                    e.trade_date,
                    pool.quantity,
                    pool.currency,
                    realized_q,
                    realized_usd_q,
                )
            )

    def _stock_dividend(self, e: StockDividend) -> None:
        value = e.value_per_share if e.value_per_share is not None else ZERO
        if e.ratio <= 0 or value < 0:
            raise LedgerError(f"stock dividend {e.id}: bad ratio or value")
        for pool in self.pools.values():
            if pool.instrument != e.instrument or pool.direction is None:
                continue
            if pool.currency != e.currency:
                raise LedgerError(f"event {e.id}: currency changed for {e.instrument}")
            sign = ONE if pool.direction == "long" else -ONE
            new_qty = pool.quantity * e.ratio
            cost = sign * value * new_qty
            cost_usd = cost * e.fx_to_usd
            pool.lots.append(
                _Lot(
                    e.id,
                    pool.account,
                    pool.instrument,
                    pool.direction,
                    e.trade_date,
                    new_qty,
                    ZERO,
                    sign * value,
                    sign * value * e.fx_to_usd,
                )
            )
            pool.quantity += new_qty
            pool.cost += cost
            pool.cost_usd += cost_usd

    # --- trades ----------------------------------------------------------

    def _existing(self, account: str, instrument: str, event_id: int) -> _Pool:
        pool = self.pools.get((account, instrument))
        if pool is None or pool.direction is None:
            raise LedgerError(
                f"event {event_id}: no open position in {instrument} ({account})"
            )
        return pool

    def _trade(
        self,
        event_id: int,
        account: str,
        instrument: str,
        side: str,
        qty: Decimal,
        price: Decimal,
        fees: Decimal,
        mult: Decimal,
        currency: str,
        fx: Decimal,
        trade_date: date,
        adjust: Decimal = ZERO,
        cash_kind: str | None = None,
    ) -> None:
        if cash_kind is not None:
            gross = qty * price * mult
            if side in ("buy", "buy_to_cover"):
                amount = _q(-(gross + fees))
            else:
                amount = _q(gross - fees)
            if amount != ZERO:
                self.cash.append(
                    CashFlow(
                        account,
                        currency,
                        amount,
                        cash_kind,
                        trade_date,
                        trade_id=event_id,
                    )
                )
        key = (account, instrument)
        pool = self.pools.setdefault(key, _Pool(account, instrument))
        if pool.currency is not None and pool.currency != currency:
            raise LedgerError(f"event {event_id}: currency changed for {instrument}")
        if side == "buy":
            if pool.direction == "short":
                raise LedgerError(
                    f"event {event_id}: buy on a short position, use buy_to_cover"
                )
            self._open(
                event_id,
                pool,
                "long",
                qty,
                price,
                fees,
                mult,
                currency,
                fx,
                trade_date,
                adjust,
            )
        elif side == "sell_short":
            if pool.direction == "long":
                raise LedgerError(
                    f"event {event_id}: sell_short on a long position, use sell"
                )
            self._open(
                event_id,
                pool,
                "short",
                qty,
                price,
                fees,
                mult,
                currency,
                fx,
                trade_date,
                adjust,
            )
        elif side == "sell":
            self._require(pool, "long", side, event_id)
            self._close(
                event_id,
                pool,
                qty,
                price,
                fees,
                mult,
                fx,
                trade_date,
                realize=True,
                currency=currency,
                adjust=adjust,
            )
        else:  # buy_to_cover
            self._require(pool, "short", side, event_id)
            self._close(
                event_id,
                pool,
                qty,
                price,
                fees,
                mult,
                fx,
                trade_date,
                realize=True,
                currency=currency,
                adjust=adjust,
            )

    @staticmethod
    def _require(pool: _Pool, direction: str, side: str, event_id: int) -> None:
        if pool.direction != direction:
            raise LedgerError(
                f"event {event_id}: {side} needs a {direction} position "
                f"in {pool.instrument}"
            )

    def _open(
        self,
        event_id: int,
        pool: _Pool,
        direction: str,
        qty: Decimal,
        price: Decimal,
        fees: Decimal,
        mult: Decimal,
        currency: str,
        fx: Decimal,
        trade_date: date,
        adjust: Decimal,
    ) -> None:
        notional = qty * price * mult
        # Long: cost = notional + fees. Short: net proceeds = notional - fees.
        sign = ONE if direction == "long" else -ONE
        cost = notional + sign * fees + adjust
        cost_usd = cost * fx
        if pool.direction is None:
            pool.direction = direction
        pool.quantity += qty
        pool.cost += cost
        pool.cost_usd += cost_usd
        pool.currency = currency
        pool.lots.append(
            _Lot(
                event_id,
                pool.account,
                pool.instrument,
                direction,
                trade_date,
                qty,
                ZERO,
                cost / qty,
                cost_usd / qty,
            )
        )

    def _close(
        self,
        event_id: int,
        pool: _Pool,
        qty: Decimal,
        price: Decimal,
        fees: Decimal,
        mult: Decimal,
        fx: Decimal,
        trade_date: date,
        *,
        realize: bool,
        currency: str,
        adjust: Decimal = ZERO,
    ) -> None:
        if qty > pool.quantity:
            raise LedgerError(
                f"event {event_id}: closing {qty} of {pool.instrument}, "
                f"only {pool.quantity} open "
                "(split a flip into a close and an open)"
            )
        notional = qty * price * mult
        if qty == pool.quantity:
            removed, removed_usd = pool.cost, pool.cost_usd
        else:
            removed = pool.cost * qty / pool.quantity
            removed_usd = pool.cost_usd * qty / pool.quantity
        if pool.direction == "long":
            proceeds = notional - fees + adjust
            realized = proceeds - removed
            realized_usd = proceeds * fx - removed_usd
        else:
            close_cost = notional + fees + adjust
            realized = removed - close_cost
            realized_usd = removed_usd - close_cost * fx
        if not realize:
            realized = ZERO
            realized_usd = ZERO
        realized_q, realized_usd_q = _q(realized), _q(realized_usd)

        allocs = _allocate(pool.lots, qty, pool.quantity)
        rem, rem_usd = realized_q, realized_usd_q
        for i, (lot, alloc) in enumerate(allocs):
            if i == len(allocs) - 1:
                lot_r, lot_r_usd = rem, rem_usd
            else:
                lot_r = _q(realized_q * alloc / qty)
                lot_r_usd = _q(realized_usd_q * alloc / qty)
                rem -= lot_r
                rem_usd -= lot_r_usd
            lot.closed_quantity += alloc
            self.lot_closures.append(
                LotClosure(event_id, lot.trade_id, alloc, lot_r, lot_r_usd)
            )
        pool.lots = [lot for lot in pool.lots if lot.remaining > ZERO]

        pool.quantity -= qty
        pool.cost -= removed
        pool.cost_usd -= removed_usd
        if pool.quantity == ZERO:
            pool.direction, pool.cost, pool.cost_usd, pool.lots = None, ZERO, ZERO, []
        self.realizations.append(
            Realization(
                event_id,
                pool.account,
                pool.instrument,
                trade_date,
                qty,
                currency,
                realized_q,
                realized_usd_q,
            )
        )

    # --- output ---------------------------------------------------------

    def _result(self) -> LedgerResult:
        positions: list[Position] = []
        lots: list[LotView] = []
        for pool in sorted(
            self.pools.values(), key=lambda p: (p.account, p.instrument)
        ):
            if pool.direction is None:
                continue
            positions.append(
                Position(
                    pool.account,
                    pool.instrument,
                    pool.direction,
                    pool.quantity,
                    pool.currency or "USD",
                    pool.cost,
                    pool.cost_usd,
                )
            )
            for lot in pool.lots:
                lots.append(
                    LotView(
                        lot.trade_id,
                        lot.account,
                        lot.instrument,
                        lot.direction,
                        lot.opened,
                        lot.open_quantity,
                        lot.closed_quantity,
                        _q(lot.cost_per_unit),
                    )
                )
        realized_native: dict[str, Decimal] = {}
        for r in self.realizations:
            realized_native[r.currency] = (
                realized_native.get(r.currency, ZERO) + r.realized
            )
        return LedgerResult(
            positions=positions,
            lots=lots,
            realizations=list(self.realizations),
            lot_closures=list(self.lot_closures),
            realized_native={c: _q(v) for c, v in realized_native.items()},
            realized_usd=_q(sum((r.realized_usd for r in self.realizations), ZERO)),
            cash_flows=list(self.cash),
        )


def _allocate(
    lots: list[_Lot], qty: Decimal, pool_qty: Decimal
) -> list[tuple[_Lot, Decimal]]:
    """Split a closing quantity over open lots, pro rata to remaining quantity.

    The last lot takes the rounding remainder, so the allocations sum to `qty`.
    """
    open_lots = [lot for lot in lots if lot.remaining > ZERO]
    if not open_lots:
        return []
    if qty == pool_qty:
        return [(lot, lot.remaining) for lot in open_lots]
    out: list[tuple[_Lot, Decimal]] = []
    left = qty
    for i, lot in enumerate(open_lots):
        if i == len(open_lots) - 1:
            alloc = min(left, lot.remaining)
        else:
            alloc = min(_q(qty * lot.remaining / pool_qty), lot.remaining, left)
        if alloc > ZERO:
            out.append((lot, alloc))
            left -= alloc
    return out
