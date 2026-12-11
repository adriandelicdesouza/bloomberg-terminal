"""Instrument domain types and the symbol resolver (ref schema, D3/D4).

Pure Python, stdlib only. Money, strikes, coupons and face values are ``Decimal``;
floats are rejected at construction. Nothing here imports ``app``.

The resolver maps user input (ticker, Yahoo symbol, OCC option symbol, ISIN,
FX pair, index shorthand) to an :class:`Instrument`. It works against an
in-memory :class:`InstrumentCatalog` that mirrors ``ref.instruments`` and
``ref.instrument_identifiers``; a database adapter fills the catalog.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import ClassVar

__all__ = [
    "BOND_PRICE_UNIT",
    "trade_multiplier",
    "AmbiguousSymbol",
    "Bond",
    "BondTerms",
    "Cash",
    "Equity",
    "ETF",
    "FxPair",
    "INDEX_ALIASES",
    "Identifier",
    "Instrument",
    "InstrumentCatalog",
    "InstrumentResolver",
    "OptionContract",
    "Resolution",
    "UnresolvedSymbol",
    "format_occ",
    "normalize_symbol",
    "parse_occ",
    "is_valid_isin",
]

# ---------------------------------------------------------------------------
# Index shorthands (ported from backend/symbols.py, PR #37)
# ---------------------------------------------------------------------------

INDEX_ALIASES: dict[str, str] = {
    "SPX": "^GSPC",
    "GSPC": "^GSPC",
    "NDX": "^NDX",
    "IXIC": "^IXIC",
    "COMP": "^IXIC",
    "DJI": "^DJI",
    "DJIA": "^DJI",
    "RUT": "^RUT",
    "VIX": "^VIX",
    "TSX": "^GSPTSE",
    "GSPTSE": "^GSPTSE",
}


def normalize_symbol(symbol: str) -> str:
    """Return the Yahoo symbol for a known index shorthand, else the input unchanged."""
    mapped = INDEX_ALIASES.get(symbol.strip().upper())
    return mapped if mapped is not None else symbol


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

_CCY_RE = re.compile(r"^[A-Z]{3}$")


def _money(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, not {type(value).__name__}")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, str)):
        return Decimal(value)
    raise TypeError(f"{name} must be Decimal, not {type(value).__name__}")


def _currency(value: str, name: str) -> str:
    if not isinstance(value, str) or not _CCY_RE.match(value):
        raise ValueError(f"{name} must be an ISO 4217 code, got {value!r}")
    return value


# ---------------------------------------------------------------------------
# Domain types
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Instrument:
    """Base reference row. ``kind`` mirrors ``ref.instruments.kind``."""

    KIND: ClassVar[str] = ""

    display_symbol: str
    name: str
    native_currency: str
    exchange_mic: str | None = None
    is_active: bool = True
    id: int | None = None

    def __post_init__(self) -> None:
        if not self.display_symbol:
            raise ValueError("display_symbol is required")
        _currency(self.native_currency, "native_currency")

    @property
    def kind(self) -> str:
        return self.KIND


@dataclass(frozen=True, kw_only=True)
class Equity(Instrument):
    KIND: ClassVar[str] = "equity"


@dataclass(frozen=True, kw_only=True)
class ETF(Instrument):
    KIND: ClassVar[str] = "etf"


@dataclass(frozen=True, kw_only=True)
class Cash(Instrument):
    """Cash in one currency. ``display_symbol`` is the currency code."""

    KIND: ClassVar[str] = "cash"


@dataclass(frozen=True, kw_only=True)
class OptionContract(Instrument):
    """Listed option. ``display_symbol`` is the 21-character OCC symbol."""

    KIND: ClassVar[str] = "option"

    underlying_symbol: str
    right: str  # "C" or "P"
    strike: Decimal
    expiry: dt.date
    style: str = "American"
    multiplier: int = 100
    multiplier_basis: str = "convention"
    deliverable: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.right not in ("C", "P"):
            raise ValueError(f"right must be 'C' or 'P', got {self.right!r}")
        if self.style not in ("American", "European"):
            raise ValueError(f"unknown exercise style {self.style!r}")
        object.__setattr__(self, "strike", _money(self.strike, "strike"))
        if self.strike <= 0:
            raise ValueError("strike must be positive")
        if self.multiplier <= 0:
            raise ValueError("multiplier must be positive")


@dataclass(frozen=True, kw_only=True)
class Bond(Instrument):
    """Bond terms (``ref.bond_terms``). ``native_currency`` is the bond currency."""

    KIND: ClassVar[str] = "bond"

    issuer: str
    coupon_rate: Decimal
    coupon_frequency: int
    day_count: str
    issue_date: dt.date
    maturity_date: dt.date
    face: Decimal
    callable: bool = False
    credit_spread: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "coupon_rate", _money(self.coupon_rate, "coupon_rate"))
        object.__setattr__(self, "face", _money(self.face, "face"))
        if self.credit_spread is not None:
            object.__setattr__(
                self, "credit_spread", _money(self.credit_spread, "credit_spread")
            )
        if self.face <= 0:
            raise ValueError("face must be positive")
        if self.maturity_date <= self.issue_date:
            raise ValueError("maturity_date must be after issue_date")
        if self.coupon_frequency not in (0, 1, 2, 4, 12):
            raise ValueError("coupon_frequency must be 0, 1, 2, 4 or 12")


# Alias with the spec's entity name.
BondTerms = Bond


@dataclass(frozen=True, kw_only=True)
class FxPair(Instrument):
    """FX pair. ``display_symbol`` is BASE/QUOTE; native currency is the quote."""

    KIND: ClassVar[str] = "fx_pair"

    base_currency: str
    quote_currency: str

    def __post_init__(self) -> None:
        _currency(self.base_currency, "base_currency")
        _currency(self.quote_currency, "quote_currency")
        if self.base_currency == self.quote_currency:
            raise ValueError("base and quote currency must differ")
        super().__post_init__()
        if self.native_currency != self.quote_currency:
            raise ValueError("an FX pair's native currency is its quote currency")


@dataclass(frozen=True, kw_only=True)
class Identifier:
    """One ``ref.instrument_identifiers`` row. Validity is inclusive; None is open."""

    scheme: str
    value: str
    instrument: Instrument
    valid_from: dt.date | None = None
    valid_to: dt.date | None = None

    def valid_on(self, on: dt.date | None) -> bool:
        if on is None:
            return True
        if self.valid_from is not None and on < self.valid_from:
            return False
        return self.valid_to is None or on <= self.valid_to


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


@dataclass
class InstrumentCatalog:
    """In-memory mirror of the reference tables, indexed by (scheme, value)."""

    instruments: list[Instrument] = field(default_factory=list)
    identifiers: list[Identifier] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._index: dict[tuple[str, str], list[Identifier]] = {}
        for ident in self.identifiers:
            self._index.setdefault((ident.scheme, ident.value.upper()), []).append(
                ident
            )

    def add(self, instrument: Instrument, *identifiers: tuple[str, str]) -> Instrument:
        """Add an instrument and ``(scheme, value)`` identifiers that point at it."""
        self.instruments.append(instrument)
        for scheme, value in identifiers:
            self.add_identifier(
                Identifier(scheme=scheme, value=value, instrument=instrument)
            )
        return instrument

    def add_identifier(self, identifier: Identifier) -> None:
        self.identifiers.append(identifier)
        self._index.setdefault(
            (identifier.scheme, identifier.value.upper()), []
        ).append(identifier)

    def lookup(
        self, scheme: str, value: str, on: dt.date | None = None
    ) -> list[Instrument]:
        """Distinct instruments carrying ``scheme``/``value`` valid on ``on``."""
        found: list[Instrument] = []
        for ident in self._index.get((scheme, value.upper()), []):
            if ident.valid_on(on) and ident.instrument not in found:
                found.append(ident.instrument)
        return found


# ---------------------------------------------------------------------------
# OCC option symbols
# ---------------------------------------------------------------------------

_OCC_RE = re.compile(
    r"^(?P<root>[A-Z][A-Z.]{0,5})\s*(?P<yy>\d{2})(?P<mm>\d{2})(?P<dd>\d{2})"
    r"(?P<right>[CP])(?P<strike>\d{8})$"
)


class UnresolvedSymbol(ValueError):
    """The symbol matches nothing in the catalog and is not a recognised form."""


class AmbiguousSymbol(ValueError):
    """The symbol matches several instruments; pass a hint (e.g. ``currency``)."""

    def __init__(self, symbol: str, candidates: list[Instrument]) -> None:
        self.symbol = symbol
        self.candidates = candidates
        listed = ", ".join(
            c.display_symbol + " " + c.native_currency for c in candidates
        )
        super().__init__(f"{symbol!r} is ambiguous: {listed}")


@dataclass(frozen=True, kw_only=True)
class ParsedOCC:
    root: str
    expiry: dt.date
    right: str
    strike: Decimal

    @property
    def osi(self) -> str:
        return format_occ(self.root, self.expiry, self.right, self.strike)


def format_occ(root: str, expiry: dt.date, right: str, strike: Decimal) -> str:
    """Return the 21-char OSI form: root padded to 6, YYMMDD, C/P, strike x 1000."""
    thousandths = int(_money(strike, "strike").scaleb(3).to_integral_value())
    if thousandths <= 0 or thousandths >= 10**8:
        raise ValueError(f"strike {strike} out of OCC range")
    return f"{root.upper():<6}{expiry:%y%m%d}{right}{thousandths:08d}"


def parse_occ(symbol: str) -> ParsedOCC | None:
    """Parse an OCC symbol (padded OSI or compact). None if not OCC-shaped.

    Raises ``UnresolvedSymbol`` if the shape matches but the date is not a real date.
    """
    match = _OCC_RE.match(symbol.strip().upper())
    if match is None:
        return None
    try:
        expiry = dt.date(2000 + int(match["yy"]), int(match["mm"]), int(match["dd"]))
    except ValueError as exc:
        raise UnresolvedSymbol(f"{symbol!r}: invalid expiry date") from exc
    strike = Decimal(match["strike"]).scaleb(-3)
    if strike <= 0:
        raise UnresolvedSymbol(f"{symbol!r}: strike must be positive")
    return ParsedOCC(
        root=match["root"], expiry=expiry, right=match["right"], strike=strike
    )


# ---------------------------------------------------------------------------
# ISIN
# ---------------------------------------------------------------------------

_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


def is_valid_isin(value: str) -> bool:
    """Shape and check digit (ISO 6166, Luhn over the expanded string)."""
    value = value.strip().upper()
    if _ISIN_RE.match(value) is None:
        return False
    expanded = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in value)
    total = 0
    for index, ch in enumerate(reversed(expanded)):
        digit = int(ch)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


# ---------------------------------------------------------------------------
# Resolver
# ---------------------------------------------------------------------------

_FX_RE = re.compile(r"^([A-Z]{3})(?:/|-)?([A-Z]{3})(?:=X)?$")


@dataclass(frozen=True, kw_only=True)
class Resolution:
    instrument: Instrument
    method: (
        str  # alias | isin | occ | identifier | fx_pair | external | occ_synthesized
    )


class InstrumentResolver:
    """Resolve user input to an instrument.

    Order: index alias, ISIN, OCC option symbol, ticker/Yahoo identifier, FX pair,
    then the optional ``external`` lookup (e.g. an OpenFIGI adapter injected by the
    caller; this package never makes HTTP calls).

    ``currency`` disambiguates listings of one ticker (for example a CAD line of an
    issuer that is also listed in USD). ``on`` restricts identifiers to their validity.
    """

    def __init__(
        self,
        catalog: InstrumentCatalog,
        *,
        external: Callable[[str], Instrument | None] | None = None,
    ) -> None:
        self._catalog = catalog
        self._external = external

    def resolve(
        self,
        symbol: str,
        *,
        on: dt.date | None = None,
        currency: str | None = None,
    ) -> Resolution:
        raw = symbol.strip()
        if not raw:
            raise UnresolvedSymbol("empty symbol")
        if currency is not None:
            currency = _currency(currency.upper(), "currency")

        alias = INDEX_ALIASES.get(raw.upper())
        if alias is not None:
            hits = self._catalog.lookup("yahoo", alias, on)
            if hits:
                return Resolution(
                    instrument=self._one(raw, hits, currency), method="alias"
                )
            raise UnresolvedSymbol(
                f"{raw!r} is the index {alias}, not a held instrument"
            )

        upper = raw.upper()
        if _ISIN_RE.match(upper):
            if not is_valid_isin(upper):
                raise UnresolvedSymbol(f"{raw!r}: ISIN check digit is invalid")
            hits = self._catalog.lookup("isin", upper, on)
            if hits:
                return Resolution(
                    instrument=self._one(raw, hits, currency), method="isin"
                )
            return self._external_or_fail(raw, "isin", currency)

        parsed = parse_occ(upper)
        if parsed is not None:
            return self._resolve_occ(raw, parsed, on, currency)

        hits = _dedupe(
            self._catalog.lookup("ticker", upper, on)
            + self._catalog.lookup("yahoo", upper, on)
        )
        if hits:
            return Resolution(
                instrument=self._one(raw, hits, currency), method="identifier"
            )

        fx = _FX_RE.match(upper)
        if fx is not None:
            pair = f"{fx[1]}/{fx[2]}"
            hits = _dedupe(
                self._catalog.lookup("ticker", pair, on)
                + self._catalog.lookup("yahoo", f"{fx[1]}{fx[2]}=X", on)
            )
            if hits:
                return Resolution(
                    instrument=self._one(raw, hits, currency), method="fx_pair"
                )

        return self._external_or_fail(raw, "ticker", currency)

    # -- helpers ---------------------------------------------------------

    def _resolve_occ(
        self,
        raw: str,
        parsed: ParsedOCC,
        on: dt.date | None,
        currency: str | None,
    ) -> Resolution:
        osi = parsed.osi
        hits = self._catalog.lookup("occ", osi, on)
        if hits:
            return Resolution(instrument=self._one(raw, hits, currency), method="occ")

        # The underlying is used for its currency only. Ambiguous or unknown roots fall
        # back to the caller's currency hint, then to USD (US-listed options).
        underlying_hits = _dedupe(
            self._catalog.lookup("ticker", parsed.root, on)
            + self._catalog.lookup("yahoo", parsed.root, on)
        )
        if currency is not None:
            underlying_hits = [
                h for h in underlying_hits if h.native_currency == currency
            ]
        option_ccy = currency or "USD"
        if len(underlying_hits) == 1:
            option_ccy = underlying_hits[0].native_currency
        contract = OptionContract(
            display_symbol=osi,
            name=f"{parsed.root} {parsed.expiry} {parsed.right} {parsed.strike}",
            native_currency=option_ccy,
            underlying_symbol=parsed.root,
            right=parsed.right,
            strike=parsed.strike,
            expiry=parsed.expiry,
        )
        return Resolution(instrument=contract, method="occ_synthesized")

    def _external_or_fail(
        self, raw: str, scheme: str, currency: str | None
    ) -> Resolution:
        if self._external is not None:
            found = self._external(raw)
            if found is not None:
                if currency is not None and found.native_currency != currency:
                    raise UnresolvedSymbol(
                        f"{raw!r}: external match is {found.native_currency}, "
                        f"not {currency}"
                    )
                return Resolution(instrument=found, method="external")
        raise UnresolvedSymbol(f"{raw!r} is not a known {scheme} in the catalog")

    @staticmethod
    def _one(raw: str, hits: list[Instrument], currency: str | None) -> Instrument:
        if currency is not None:
            hits = [h for h in hits if h.native_currency == currency]
            if not hits:
                raise UnresolvedSymbol(f"{raw!r} has no {currency} listing")
        if len(hits) > 1:
            raise AmbiguousSymbol(raw, hits)
        return hits[0]


def _dedupe(items: Iterable[Instrument]) -> list[Instrument]:
    out: list[Instrument] = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


# ---------------------------------------------------------------------------
# Trade and mark multipliers (one rule for booking, preview, ledger and NAV)
# ---------------------------------------------------------------------------

BOND_PRICE_UNIT = Decimal("0.01")  # bond price is per 100 face; quantity is face


def trade_multiplier(
    kind: str, option_multiplier: int | Decimal | None = None
) -> Decimal:
    """Factor that turns quantity x price into cash and market value.

    - option: contracts x premium x shares per contract (the stored multiplier, 100
      for equity options). A missing or non-positive multiplier is refused.
    - bond: the quantity is face amount and the price is per 100 face, so 0.01.
    - anything else: 1.
    """
    if kind == "option":
        if option_multiplier is None or Decimal(option_multiplier) <= 0:
            raise ValueError("option multiplier must be a positive contract multiplier")
        return Decimal(option_multiplier)
    if kind == "bond":
        return BOND_PRICE_UNIT
    return Decimal(1)
