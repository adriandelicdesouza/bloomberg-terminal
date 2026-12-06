# Security tab 4: DES (Description)

Opened by `<TICKER> DES` or `4`. The shell is in [SEC.md](SEC.md). The mockup has no design for this tab (it says "Description is designed in a later issue"), so the layout follows the FA conventions.

## Panels

Two columns: the left is `flex: 3 1 560px`, the right is `flex: 2 1 380px`.

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `Profile ▾` | left | `Open filing index` (link to the SEC EDGAR company page) |
| 2 | `Identifiers ▾` | right | — |
| 3 | `Locations ▾` | right | — |

## Tables

**Profile.** Rows 11–19: `Name`, `Sector`, `Industry`, `Exchange`, `Currency`, `Fiscal year end`, `Employees`, `Description` (wrapped text, the one place text wraps), and `Website` (a link that opens in a new tab with `rel="noopener noreferrer"`). Source: SEC submissions, with OpenFIGI for exchange and security type.

**Identifiers.** Rows 21–29.

| Label | API field | Format | Click |
|---|---|---|---|
| Ticker | `ticker` | text | — |
| CIK | `cik` | 10-digit, zero-padded | the SEC EDGAR company link |
| FIGI | `figi` | text | — |
| Composite FIGI | `composite_figi` | text | — |
| Security type | `security_type` | text | — |
| Yahoo symbol | `provider_symbols.yfinance` | text | — |

**Locations.** Rows 31–39: `Headquarters` (from SEC submissions `addresses.business`), then any manual locations.

Until [O5](../../01-decisions.md#o5) is decided ([FQ10](../open-questions.md#fq10)), the panel's footnote reads `Headquarters only (more locations need O5)`. Each location has a `GEO` link that opens the map centred on it (`GEO ?at=lat,lon`) once the GIS page is live.

## Keys

None. Hints: `5 financials · 6 ownership · GEO map`.

## API

```text
GET /api/instruments/{id}            -> Instrument (identifiers, exchange, currency, provider symbols)
GET /api/instruments/{id}/profile    -> {name, sector, industry, fiscal_year_end, employees, description, website, source, as_of} (each Val)
GET /api/instruments/{id}/locations  -> {rows: {kind: "hq"|"manual", label, address, lat?, lon?, source}[]}
```

These are proposed for [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112) (instruments), with data from [#83](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/83) (SEC submissions) and [#94](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/94) (OpenFIGI).

## States

- **Refresh:** 24 h stale time.
- **Non-US filer:** the Profile panel shows the `non_us_filer` state, while Identifiers still render.
- **Missing fields:** each one shows `n/a` with its reason.

## Replaces

The stock detail header (name, sector, market cap and description from `/api/stock/{t}`). Market cap and price ratios move to FA Ratios.

## Wireframe

```text
<shell: AAPL US Equity · Description · 4) active>
┌Profile ▾──────────────────────────────────────────────────────┐ ┌Identifiers ▾──────────────────────────┐
│11) Name             Apple Inc                                 │ │21) Ticker        AAPL                 │
│12) Sector           Technology                                │ │22) CIK           0000320193           │
│...                                                            │ └───────────────────────────────────────┘
│18) Description      Apple Inc. designs, manufactures and ...  │ ┌Locations ▾────────────────────────────┐
│                     wraps here ...                            │ │31) Headquarters  One Apple Park Way…  │
└───────────────────────────────────────────────────────────────┘ │Headquarters only (more locations O5)  │
                                                                  └───────────────────────────────────────┘
```
