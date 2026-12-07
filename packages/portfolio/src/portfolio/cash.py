"""Cash ledger (#100, D31): cash rows, balances and reversals.

Pure Decimal arithmetic, no I/O. Cash comes from two sources:

- Derived flows are produced by `portfolio.ledger.build_ledger`: trade cash
  (kind `trade`, or `option_premium` for an option trade), the strike leg of an
  assignment (kind `assignment`) and cash dividends (kind `dividend`, paid on the
  position held at the ex-date). Trade cash includes fees, as in the cost basis (D31).
- Manual entries (`CashEntry`) are deposits, withdrawals, standalone fees,
  coupons, interest and FX conversion legs, supplied by the caller.

Sign convention: positive is cash in, negative is cash out.

Corrections are append-only. A manual reversing entry sets `corrects_id` to the
original and carries the mirror amount, the same account, currency and kind. The
original is either a manual entry or a cash dividend (its corporate action id).
Both rows stay in the input and balances skip both. Trade cash is corrected by
reversing the trade (see `ledger.find_voided`), not by a cash row.

Ids: manual entry ids must be unique, and must not reuse a trade id or corporate
action id that appears in the derived flows.

Balances are native. The `cash_ledger` table has no FX column, so USD cash
values need the FX rate from `market.fx_daily` at the view layer.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

Q8 = Decimal("0.00000001")
ZERO = Decimal(0)

CASH_KINDS = (
    "deposit",
    "withdrawal",
    "trade",
    "fee",
    "dividend",
    "coupon",
    "interest",
    "fx_conversion",
    "option_premium",
    "expiry",
    "assignment",
)
# Kinds that the ledger derives from trades and corporate actions.
DERIVED_KINDS = ("trade", "option_premium", "assignment", "dividend")
# Derived kinds that a manual reversing entry may cancel. Trade cash is cancelled
# by reversing the trade instead.
REVERSIBLE_DERIVED_KINDS = ("dividend",)


class CashError(ValueError):
    """A cash entry is invalid or cannot be applied."""


def _q(value: Decimal) -> Decimal:
    return value.quantize(Q8, rounding=ROUND_HALF_EVEN)


@dataclass(frozen=True)
class CashEntry:
    """A manual cash row. Amount is signed (positive is cash in)."""

    id: int
    account: str
    currency: str
    amount: Decimal
    kind: str
    entry_date: date
    trade_id: int | None = None
    corporate_action_id: int | None = None
    corrects_id: int | None = None

    def __post_init__(self) -> None:
        if self.kind not in CASH_KINDS:
            raise CashError(f"cash entry {self.id}: bad kind {self.kind!r}")
        if self.amount == ZERO:
            raise CashError(f"cash entry {self.id}: amount must not be zero")
        if self.corrects_id == self.id:
            raise CashError(f"cash entry {self.id}: cannot correct itself")


@dataclass(frozen=True)
class CashFlow:
    """A cash row derived by the ledger from a trade or a corporate action."""

    account: str
    currency: str
    amount: Decimal
    kind: str
    entry_date: date
    trade_id: int | None = None
    corporate_action_id: int | None = None

    def __post_init__(self) -> None:
        if self.kind not in CASH_KINDS:
            raise CashError(f"cash flow: bad kind {self.kind!r}")
        if self.amount == ZERO:
            raise CashError("cash flow: amount must not be zero")


@dataclass(frozen=True)
class CashBalance:
    account: str
    currency: str
    balance: Decimal


def _voided(
    manual: list[CashEntry], derived: list[CashFlow]
) -> tuple[set[int], set[int]]:
    """Indexes of voided manual entries and voided derived flows."""
    man_index: dict[int, int] = {}
    for i, m in enumerate(manual):
        if m.id in man_index:
            raise CashError(f"cash entry ids must be unique: {m.id}")
        man_index[m.id] = i

    dividend_index: dict[tuple[int, str, str, str], int] = {}
    source_ids: set[int] = set()
    for j, f in enumerate(derived):
        if f.trade_id is not None:
            source_ids.add(f.trade_id)
        if f.corporate_action_id is not None:
            source_ids.add(f.corporate_action_id)
            if f.kind in REVERSIBLE_DERIVED_KINDS:
                key = (f.corporate_action_id, f.account, f.currency, f.kind)
                if key in dividend_index:
                    raise CashError(
                        f"duplicate {f.kind} flow for corporate action "
                        f"{f.corporate_action_id} ({f.account})"
                    )
                dividend_index[key] = j
    clash = sorted(set(man_index) & source_ids)
    if clash:
        raise CashError(f"cash entry ids clash with trade or action ids: {clash}")

    voided_m: set[int] = set()
    voided_d: set[int] = set()
    for i, m in enumerate(manual):
        if m.corrects_id is None:
            continue
        if m.corrects_id in man_index:
            oi = man_index[m.corrects_id]
            orig = manual[oi]
            if orig.corrects_id is not None:
                raise CashError(
                    f"cash entry {m.id} cannot correct reversing entry {orig.id}"
                )
            if (orig.account, orig.currency, orig.kind) != (
                m.account,
                m.currency,
                m.kind,
            ):
                raise CashError(f"cash entry {m.id} does not match {orig.id}")
            if m.amount != -orig.amount:
                raise CashError(f"cash entry {m.id} is not the mirror of {orig.id}")
            if oi in voided_m:
                raise CashError(f"cash entry {orig.id} is already corrected")
            voided_m.add(oi)
        else:
            key = (m.corrects_id, m.account, m.currency, m.kind)
            j = dividend_index.get(key)
            if j is None:
                raise CashError(
                    f"cash entry {m.id} corrects unknown entry {m.corrects_id}"
                )
            if m.amount != -derived[j].amount:
                raise CashError(
                    f"cash entry {m.id} is not the mirror of {m.corrects_id}"
                )
            if j in voided_d:
                raise CashError(f"cash flow for {m.corrects_id} is already corrected")
            voided_d.add(j)
        voided_m.add(i)
    return voided_m, voided_d


def cash_balances(
    manual: Iterable[CashEntry], derived: Iterable[CashFlow]
) -> list[CashBalance]:
    """Native cash balance per (account, currency) after reversals.

    Raises CashError on a bad reversal, a duplicate id or an id clash.
    """
    manual_list = list(manual)
    derived_list = list(derived)
    voided_m, voided_d = _voided(manual_list, derived_list)
    totals: dict[tuple[str, str], Decimal] = {}
    for i, m in enumerate(manual_list):
        key = (m.account, m.currency)
        totals.setdefault(key, ZERO)
        if i not in voided_m:
            totals[key] += m.amount
    for j, f in enumerate(derived_list):
        key = (f.account, f.currency)
        totals.setdefault(key, ZERO)
        if j not in voided_d:
            totals[key] += f.amount
    return [
        CashBalance(account, currency, _q(value))
        for (account, currency), value in sorted(totals.items())
    ]
