"""NAV and the P&L reconciliation identity (issue #101, D24, D31).

Pure Decimal arithmetic, no I/O. The caller supplies the ledger events, the
manual cash rows, the end-of-period marks and the end-of-period FX rates.

For a book that starts empty (NAV start = 0) and runs to `end`:

    Σ realized + Σ unrealized + Σ income = NAV(end) − Σ net external flows     (native)

per account and native currency. Realized and unrealized are net of fees: the
ledger puts buy fees in cost basis (D31) and reduces sale proceeds by sell
fees. So the fee term of the spec is carried inside those two numbers and is
reported as a memo, not subtracted a second time.

Return of capital is excluded from income. It reduces cost basis, which raises
unrealized P&L by the same amount, and the cash it pays is already in NAV.

USD: NAV is translated at the end-of-period rate. The local components are
translated at the same rate, and the difference is reported as the FX effect.
With constant rates the FX effect is zero, which the tests check.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from portfolio.cash import CashEntry, CashFlow, cash_balances
from portfolio.ledger import (
    Event,
    LedgerResult,
    Position,
    ReturnOfCapital,
    Trade,
    build_ledger,
)

ZERO = Decimal(0)
TOLERANCE = Decimal("0.00000001")
INCOME_KINDS = ("dividend", "coupon", "interest")
EXTERNAL_KINDS = ("deposit", "withdrawal", "fx_conversion")
# Manual fee rows are not in trade cash. They are a P&L term, signed negative.
FEE_KINDS = ("fee",)


class ReconciliationError(AssertionError):
    """The P&L identity does not hold."""


@dataclass(frozen=True)
class Marks:
    """End-of-period prices per instrument, in native currency, and multipliers."""

    prices: Mapping[str, Decimal]
    multipliers: Mapping[str, Decimal] = field(default_factory=dict)
    currency: Mapping[str, str] = field(default_factory=dict)

    def price(self, instrument: str) -> Decimal:
        if instrument not in self.prices:
            raise ReconciliationError(f"no end-of-period mark for {instrument}")
        return self.prices[instrument]

    def multiplier(self, instrument: str) -> Decimal:
        return self.multipliers.get(instrument, Decimal(1))


@dataclass(frozen=True)
class NavSnapshot:
    """NAV at one date. `native` is per currency; `usd` is the translated total."""

    native: dict[str, Decimal]
    market_value: dict[str, Decimal]
    cash: dict[str, Decimal]
    usd: Decimal


@dataclass(frozen=True)
class Components:
    """One side of the identity, in one currency (or in USD)."""

    realized: Decimal
    unrealized: Decimal
    income: Decimal
    external: Decimal
    nav_end: Decimal
    fees_memo: Decimal = ZERO

    @property
    def pnl(self) -> Decimal:
        return self.realized + self.unrealized + self.income

    @property
    def residual(self) -> Decimal:
        """NAV(end) − NAV(start) − external − (realized + unrealized + income).

        NAV(start) is zero for every book this module reconciles.
        """
        return self.nav_end - self.external - self.pnl


@dataclass(frozen=True)
class Reconciliation:
    end: date
    native: dict[str, Components]
    usd: Components
    fx_effect_usd: Decimal
    nav: NavSnapshot
    ledger: LedgerResult

    def assert_holds(self) -> None:
        # The gate is per native currency. The USD residual is the FX effect by
        # definition, so it is not a gate; it is checked by its own tests.
        bad = {
            c: v.residual for c, v in self.native.items() if abs(v.residual) > TOLERANCE
        }
        if bad:
            raise ReconciliationError(f"P&L identity broken on {self.end}: {bad}")


def _market_value(position: Position, marks: Marks) -> Decimal:
    sign = Decimal(1) if position.direction == "long" else Decimal(-1)
    price = marks.price(position.instrument)
    mult = marks.multiplier(position.instrument)
    return sign * position.quantity * price * mult


def _signed_basis(position: Position) -> Decimal:
    """Cost for a long, negative net proceeds for a short (the MV sign)."""
    return position.cost_basis if position.direction == "long" else -position.cost_basis


def _signed_basis_usd(position: Position) -> Decimal:
    return (
        position.cost_basis_usd
        if position.direction == "long"
        else -position.cost_basis_usd
    )


def snapshot(
    ledger: LedgerResult,
    manual: Iterable[CashEntry],
    marks: Marks,
    fx: Mapping[str, Decimal],
    end: date,
) -> NavSnapshot:
    """NAV(end) per currency and in USD. Raises if a mark or FX rate is missing."""
    cash_rows = cash_balances(manual, ledger.cash_flows)
    cash: dict[str, Decimal] = {}
    for row in cash_rows:
        cash[row.currency] = cash.get(row.currency, ZERO) + row.balance
    mv: dict[str, Decimal] = {}
    for pos in ledger.positions:
        mv[pos.currency] = mv.get(pos.currency, ZERO) + _market_value(pos, marks)
    native: dict[str, Decimal] = {}
    for ccy in set(cash) | set(mv):
        native[ccy] = cash.get(ccy, ZERO) + mv.get(ccy, ZERO)
    usd = ZERO
    for ccy, value in native.items():
        if ccy not in fx:
            raise ReconciliationError(f"no end-of-period FX rate for {ccy} on {end}")
        usd += value * fx[ccy]
    return NavSnapshot(native=native, market_value=mv, cash=cash, usd=usd)


def reconcile(
    events: Iterable[Event],
    manual: Iterable[CashEntry],
    marks: Marks,
    fx: Mapping[str, Decimal],
    end: date,
) -> Reconciliation:
    """Build the ledger up to `end` and compute both sides of the identity."""
    events = [e for e in events if e.trade_date <= end]
    manual = [m for m in manual if m.entry_date <= end]
    ledger = build_ledger(events)
    nav = snapshot(ledger, manual, marks, fx, end)

    roc_ids = {e.id for e in events if isinstance(e, ReturnOfCapital)}
    voided_trade_ids = _voided_trade_ids(events)

    realized: dict[str, Decimal] = {}
    for r in ledger.realizations:
        realized[r.currency] = realized.get(r.currency, ZERO) + r.realized
    realized_usd_total = ledger.realized_usd

    unrealized: dict[str, Decimal] = {}
    unrealized_usd: Decimal = ZERO
    for pos in ledger.positions:
        mv = _market_value(pos, marks)
        unrealized[pos.currency] = unrealized.get(pos.currency, ZERO) + (
            mv - _signed_basis(pos)
        )
        unrealized_usd += (mv * fx[pos.currency]) - _signed_basis_usd(pos)

    income: dict[str, Decimal] = {}
    external: dict[str, Decimal] = {}
    fees: dict[str, Decimal] = {}
    for f in _all_flows(ledger.cash_flows, manual, roc_ids):
        if f.kind in INCOME_KINDS and not _is_roc(f, roc_ids):
            income[f.currency] = income.get(f.currency, ZERO) + f.amount
        elif f.kind in FEE_KINDS:
            income[f.currency] = income.get(f.currency, ZERO) + f.amount
        elif f.kind in EXTERNAL_KINDS:
            external[f.currency] = external.get(f.currency, ZERO) + f.amount
    for e in events:
        if isinstance(e, Trade) and e.id not in voided_trade_ids:
            fees[e.currency] = fees.get(e.currency, ZERO) + e.fees

    native: dict[str, Components] = {}
    for ccy in sorted(
        set(nav.native) | set(realized) | set(unrealized) | set(income) | set(external)
    ):
        native[ccy] = Components(
            realized=realized.get(ccy, ZERO),
            unrealized=unrealized.get(ccy, ZERO),
            income=income.get(ccy, ZERO),
            external=external.get(ccy, ZERO),
            nav_end=nav.native.get(ccy, ZERO),
            fees_memo=fees.get(ccy, ZERO),
        )

    # USD: every local component is translated at the end rate. The residual
    # between the translated identity and the translated NAV is the FX effect.
    usd_realized = realized_usd_total
    usd_income = sum((v.income * fx[c] for c, v in native.items()), ZERO)
    usd_external = sum((v.external * fx[c] for c, v in native.items()), ZERO)
    usd = Components(
        realized=usd_realized,
        unrealized=unrealized_usd,
        income=usd_income,
        external=usd_external,
        nav_end=nav.usd,
    )
    fx_effect = usd.residual
    return Reconciliation(
        end=end,
        native=native,
        usd=usd,
        fx_effect_usd=fx_effect,
        nav=nav,
        ledger=ledger,
    )


def _voided_trade_ids(events: list[Event]) -> set[int]:
    from portfolio.ledger import find_voided

    return find_voided(events)


def _is_roc(flow: CashFlow, roc_ids: set[int]) -> bool:
    return flow.corporate_action_id is not None and flow.corporate_action_id in roc_ids


def _all_flows(
    derived: Iterable[CashFlow], manual: Iterable[CashEntry], roc_ids: set[int]
) -> list[CashFlow]:
    """Derived flows plus manual rows, after reversals. Voided rows are dropped."""
    from portfolio.cash import _voided

    derived_list = list(derived)
    manual_list = list(manual)
    voided_m, voided_d = _voided(manual_list, derived_list)
    out: list[CashFlow] = []
    for j, f in enumerate(derived_list):
        if j not in voided_d:
            out.append(f)
    for i, m in enumerate(manual_list):
        if i not in voided_m:
            out.append(
                CashFlow(
                    account=m.account,
                    currency=m.currency,
                    amount=m.amount,
                    kind=m.kind,
                    entry_date=m.entry_date,
                    trade_id=m.trade_id,
                    corporate_action_id=m.corporate_action_id,
                )
            )
    return out
