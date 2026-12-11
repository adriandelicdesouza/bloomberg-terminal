import datetime as dt
from decimal import Decimal

import pytest
from portfolio.instruments import (
    AmbiguousSymbol,
    Bond,
    Cash,
    Equity,
    FxPair,
    Identifier,
    InstrumentCatalog,
    InstrumentResolver,
    OptionContract,
    UnresolvedSymbol,
    format_occ,
    is_valid_isin,
    normalize_symbol,
    parse_occ,
)


@pytest.fixture
def catalog() -> InstrumentCatalog:
    cat = InstrumentCatalog()
    cat.add(
        Equity(
            display_symbol="AAPL",
            name="Apple",
            native_currency="USD",
            exchange_mic="XNAS",
        ),
        ("ticker", "AAPL"),
        ("yahoo", "AAPL"),
        ("isin", "US0378331005"),
    )
    cat.add(
        Equity(
            display_symbol="RY",
            name="Royal Bank (TSX)",
            native_currency="CAD",
            exchange_mic="XTSE",
        ),
        ("ticker", "RY"),
        ("yahoo", "RY.TO"),
    )
    cat.add(
        Equity(
            display_symbol="RY",
            name="Royal Bank (NYSE ADR)",
            native_currency="USD",
            exchange_mic="XNYS",
        ),
        ("ticker", "RY"),
    )
    cat.add(
        Equity(
            display_symbol="BBD.B",
            name="Bombardier B (TSX)",
            native_currency="CAD",
            exchange_mic="XTSE",
        ),
        ("ticker", "BBD.B"),
        ("yahoo", "BBD-B.TO"),
    )
    cat.add(
        Equity(
            display_symbol="AAPL-OLD", name="Expired mapping", native_currency="USD"
        ),
        ("ticker", "AAPLX"),
    )
    cat.add_identifier(
        Identifier(
            scheme="ticker",
            value="ZZZZ",
            instrument=Equity(display_symbol="ZZZZ", name="Old", native_currency="USD"),
            valid_from=dt.date(2020, 1, 1),
            valid_to=dt.date(2021, 12, 31),
        )
    )
    cat.add(
        FxPair(
            display_symbol="EUR/USD",
            name="Euro / US dollar",
            native_currency="USD",
            base_currency="EUR",
            quote_currency="USD",
        ),
        ("yahoo", "EURUSD=X"),
        ("ticker", "EUR/USD"),
    )
    cat.add(
        Equity(display_symbol="SPY", name="SPDR S&P 500", native_currency="USD"),
        ("ticker", "SPY"),
    )
    cat.add(
        Equity(display_symbol="AAPL", name="Apple (CAD line)", native_currency="CAD"),
        ("yahoo", "AAPL.TO"),
    )
    aapl_occ_contract = OptionContract(
        display_symbol="AAPL  250117C00150000",
        name="AAPL 2025-01-17 C 150",
        native_currency="USD",
        underlying_symbol="AAPL",
        right="C",
        strike=Decimal("150"),
        expiry=dt.date(2025, 1, 17),
    )
    cat.add(aapl_occ_contract, ("occ", "AAPL  250117C00150000"))
    return cat


# -- alias ------------------------------------------------------------------


@pytest.mark.parametrize(
    "typed, expected",
    [
        ("SPX", "^GSPC"),
        ("spx", "^GSPC"),
        ("TSX", "^GSPTSE"),
        ("AAPL", "AAPL"),
        ("^GSPC", "^GSPC"),
        # Ported from the legacy backend/symbols.py cases (tests/test_symbols.py).
        (" Spx ", "^GSPC"),
        ("GSPC", "^GSPC"),
        ("NDX", "^NDX"),
        ("IXIC", "^IXIC"),
        ("COMP", "^IXIC"),
        ("DJI", "^DJI"),
        ("DJIA", "^DJI"),
        ("RUT", "^RUT"),
        ("VIX", "^VIX"),
        ("gsptse", "^GSPTSE"),
    ],
)
def test_normalize_symbol(typed, expected):
    assert normalize_symbol(typed) == expected


def test_index_alias_is_not_a_holding(catalog):
    resolver = InstrumentResolver(catalog)
    with pytest.raises(UnresolvedSymbol, match="index"):
        resolver.resolve("SPX")


def test_index_alias_resolves_when_catalogued(catalog):
    catalog.add(
        Equity(display_symbol="^GSPC", name="S&P 500 index", native_currency="USD"),
        ("yahoo", "^GSPC"),
    )
    res = InstrumentResolver(catalog).resolve("spx")
    assert res.method == "alias"
    assert res.instrument.display_symbol == "^GSPC"


# -- OCC ----------------------------------------------------------------------


def test_parse_occ_padded_and_compact_agree():
    padded = parse_occ("AAPL  250117C00150000")
    compact = parse_occ("AAPL250117C00150000")
    assert padded == compact
    assert padded.root == "AAPL"
    assert padded.expiry == dt.date(2025, 1, 17)
    assert padded.right == "C"
    assert padded.strike == Decimal("150")


def test_parse_occ_fractional_strike_is_exact_decimal():
    parsed = parse_occ("SPY   261218P00512500")
    assert parsed.strike == Decimal("512.5")
    assert parsed.right == "P"


def test_parse_occ_returns_none_for_non_occ():
    assert parse_occ("AAPL") is None
    assert parse_occ("RY.TO") is None


def test_parse_occ_rejects_impossible_date():
    with pytest.raises(UnresolvedSymbol, match="invalid expiry"):
        parse_occ("AAPL  251345C00150000")


def test_format_occ_round_trip():
    osi = format_occ("aapl", dt.date(2025, 1, 17), "C", Decimal("150"))
    assert osi == "AAPL  250117C00150000"
    assert parse_occ(osi).osi == osi


def test_format_occ_rejects_out_of_range_strike():
    with pytest.raises(ValueError):
        format_occ("AAPL", dt.date(2025, 1, 17), "C", Decimal("0"))


def test_occ_resolves_via_identifier(catalog):
    res = InstrumentResolver(catalog).resolve("AAPL250117C00150000")
    assert res.method == "occ"
    assert isinstance(res.instrument, OptionContract)


def test_occ_unlisted_is_synthesised_with_underlying_currency(catalog):
    res = InstrumentResolver(catalog).resolve("AAPL  260116P00200000")
    assert res.method == "occ_synthesized"
    opt = res.instrument
    assert opt.kind == "option"
    assert opt.underlying_symbol == "AAPL"
    assert opt.right == "P"
    assert opt.strike == Decimal("200")
    assert opt.multiplier == 100
    assert opt.multiplier_basis == "convention"
    assert opt.native_currency == "USD"
    assert opt.id is None


def test_occ_for_cad_underlying_uses_cad_hint(catalog):
    # RY has a TSX and an NYSE listing, so the root is ambiguous without a hint.
    res = InstrumentResolver(catalog).resolve("RY  260116C00120000", currency="CAD")
    assert res.instrument.native_currency == "CAD"


def test_occ_ambiguous_root_without_hint_defaults_to_usd(catalog):
    res = InstrumentResolver(catalog).resolve("RY  260116C00120000")
    assert res.method == "occ_synthesized"
    assert res.instrument.native_currency == "USD"


# -- ISIN ---------------------------------------------------------------------


def test_isin_check_digit():
    assert is_valid_isin("US0378331005")
    assert not is_valid_isin("US0378331006")
    assert not is_valid_isin("US037833100")
    assert not is_valid_isin("us0378331005x")


def test_isin_resolves(catalog):
    res = InstrumentResolver(catalog).resolve("us0378331005")
    assert res.method == "isin"
    assert res.instrument.display_symbol == "AAPL"


def test_isin_bad_check_digit_rejected(catalog):
    with pytest.raises(UnresolvedSymbol, match="check digit"):
        InstrumentResolver(catalog).resolve("US0378331006")


# -- tickers, CAD listings -----------------------------------------------------


def test_yahoo_tsx_symbol_resolves_to_cad_listing(catalog):
    res = InstrumentResolver(catalog).resolve("RY.TO")
    assert res.instrument.native_currency == "CAD"
    assert res.instrument.exchange_mic == "XTSE"


def test_bare_ticker_with_cad_hint_picks_tsx_listing(catalog):
    res = InstrumentResolver(catalog).resolve("RY", currency="CAD")
    assert res.instrument.display_symbol == "RY"
    assert res.instrument.native_currency == "CAD"


def test_bare_ticker_with_usd_hint_picks_adr(catalog):
    res = InstrumentResolver(catalog).resolve("ry", currency="usd")
    assert res.instrument.native_currency == "USD"


def test_bare_ticker_without_hint_is_ambiguous(catalog):
    with pytest.raises(AmbiguousSymbol) as info:
        InstrumentResolver(catalog).resolve("RY")
    assert len(info.value.candidates) == 2


def test_dotted_ticker_maps_to_yahoo_form(catalog):
    res = InstrumentResolver(catalog).resolve("BBD-B.TO")
    assert res.instrument.display_symbol == "BBD.B"
    assert res.instrument.native_currency == "CAD"


def test_ticker_with_wrong_currency_hint_rejected(catalog):
    with pytest.raises(UnresolvedSymbol, match="no EUR listing"):
        InstrumentResolver(catalog).resolve("RY", currency="EUR")


def test_same_symbol_cad_and_usd_listings_resolved_by_hint(catalog):
    cad = InstrumentResolver(catalog).resolve("AAPL.TO")
    assert cad.instrument.native_currency == "CAD"
    usd = InstrumentResolver(catalog).resolve("AAPL", currency="USD")
    assert usd.instrument.native_currency == "USD"


def test_identifier_validity_window(catalog):
    resolver = InstrumentResolver(catalog)
    assert (
        resolver.resolve("ZZZZ", on=dt.date(2021, 6, 1)).instrument.display_symbol
        == "ZZZZ"
    )
    with pytest.raises(UnresolvedSymbol):
        resolver.resolve("ZZZZ", on=dt.date(2023, 6, 1))


def test_unknown_ticker_unresolved(catalog):
    with pytest.raises(UnresolvedSymbol, match="not a known ticker"):
        InstrumentResolver(catalog).resolve("NOPE")


def test_empty_symbol_unresolved(catalog):
    with pytest.raises(UnresolvedSymbol):
        InstrumentResolver(catalog).resolve("   ")


def test_external_lookup_used_only_as_fallback(catalog):
    calls = []

    def external(symbol):
        calls.append(symbol)
        if symbol == "NEWCO":
            return Equity(display_symbol="NEWCO", name="New Co", native_currency="USD")
        return None

    resolver = InstrumentResolver(catalog, external=external)
    assert resolver.resolve("NEWCO").method == "external"
    assert resolver.resolve("SPY").method == "identifier"
    assert calls == ["NEWCO"]


def test_external_lookup_currency_guard(catalog):
    resolver = InstrumentResolver(
        catalog,
        external=lambda s: Equity(display_symbol=s, name=s, native_currency="USD"),
    )
    with pytest.raises(UnresolvedSymbol, match="external match is USD"):
        resolver.resolve("NEWCO", currency="CAD")


# -- FX --------------------------------------------------------------------------


@pytest.mark.parametrize("typed", ["EURUSD=X", "EUR/USD", "eur-usd", "EURUSD"])
def test_fx_pair_forms_resolve(catalog, typed):
    res = InstrumentResolver(catalog).resolve(typed)
    assert res.method in ("identifier", "fx_pair")
    assert res.instrument.kind == "fx_pair"
    assert res.instrument.native_currency == "USD"


def test_fx_pair_currency_must_differ():
    with pytest.raises(ValueError):
        FxPair(
            display_symbol="USD/USD",
            name="x",
            native_currency="USD",
            base_currency="USD",
            quote_currency="USD",
        )


# -- domain types ------------------------------------------------------------------


def test_float_money_rejected():
    with pytest.raises(TypeError):
        OptionContract(
            display_symbol="AAPL  250117C00150000",
            name="x",
            native_currency="USD",
            underlying_symbol="AAPL",
            right="C",
            strike=150.0,
            expiry=dt.date(2025, 1, 17),
        )


def test_option_validation():
    base = dict(
        display_symbol="AAPL  250117C00150000",
        name="x",
        native_currency="USD",
        underlying_symbol="AAPL",
        expiry=dt.date(2025, 1, 17),
        strike=Decimal("150"),
    )
    with pytest.raises(ValueError):
        OptionContract(right="X", **base)
    with pytest.raises(ValueError):
        OptionContract(right="C", style="Bermudan", **base)
    with pytest.raises(ValueError):
        OptionContract(right="C", **{**base, "strike": Decimal("0")})


def test_bond_validation_and_decimals():
    bond = Bond(
        display_symbol="UST-2030",
        name="Treasury 2030",
        native_currency="USD",
        issuer="US Treasury",
        coupon_rate=Decimal("0.04125"),
        coupon_frequency=2,
        day_count="ACT/ACT",
        issue_date=dt.date(2020, 1, 1),
        maturity_date=dt.date(2030, 1, 1),
        face=Decimal("1000"),
    )
    assert bond.kind == "bond"
    assert bond.callable is False
    assert bond.credit_spread is None
    with pytest.raises(ValueError):
        Bond(
            display_symbol="X",
            name="X",
            native_currency="USD",
            issuer="X",
            coupon_rate=Decimal("0"),
            coupon_frequency=2,
            day_count="ACT/ACT",
            issue_date=dt.date(2020, 1, 1),
            maturity_date=dt.date(2019, 1, 1),
            face=Decimal("1"),
        )


def test_cash_and_currency_validation():
    cash = Cash(display_symbol="CAD", name="Canadian dollars", native_currency="CAD")
    assert cash.kind == "cash"
    with pytest.raises(ValueError):
        Equity(display_symbol="X", name="X", native_currency="usd")


def test_instruments_are_immutable():
    eq = Equity(display_symbol="SPY", name="SPDR", native_currency="USD")
    with pytest.raises(AttributeError):
        eq.name = "other"  # type: ignore[misc]
