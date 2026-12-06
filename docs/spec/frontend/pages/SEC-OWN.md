# Security tab 6: OWN (Ownership)

Opened by `<TICKER> OWN` or `6`. The shell is in [SEC.md](SEC.md). The mockup has no design for this tab, so the layout follows the FA conventions.

## Panels

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `Institutional Holders · SEC 13F · {quarter} ▾` | left (`flex: 3 1 640px`) | `Quarter…`, `Show: top 25 / 50 / all` |
| 2 | `Insider Transactions · SEC Form 4 · 6M ▾` | right (`flex: 2 1 380px`) | `Lookback 3M / 6M / 1Y`, `Show: buys / sells / all` |
| 3 | `Short Interest · FINRA ▾` | right, under 2 | — |

## Tables

**Institutional Holders.** Rows 11–60.

| Label | API field | Format | Align | Sort | Colour |
|---|---|---|---|---|---|
| Holder | `filer_name` | text | left | yes | label |
| Shares | `shares` | `qty` | right | yes | — |
| % Out | `pct_outstanding` | `pct` 2 dp | right | yes (default desc) | — |
| Value USD | `value_usd` | `moneyAbbr` | right | yes | — |
| Chg Shares | `chg_shares` | signed `qty` | right | yes | sign |
| Chg % | `chg_pct` | `pctChg`; new positions show `NEW` | right | yes | sign |
| Filed | `filed_at` | date | right | yes | — |

Clicking a holder opens its 13F filing URL. 13F data lags by up to 45 days after quarter end, so the header names the quarter and the footnote says `13F filings lag quarter end by up to 45 days`.

**Insider Transactions.** Rows 61–89.

| Label | API field | Format | Colour |
|---|---|---|---|
| Date | `tx_date` | date | label |
| Insider | `name` | text | — |
| Role | `role` | text | — |
| Code | `code` (`P` buy, `S` sale, `A` award, `M` exercise) with its word | text | P up, S down, always as a word |
| Shares | `shares` | signed `qty` | sign |
| Price | `price` | `price` | — |
| Owned after | `owned_after` | `qty` | — |

Clicking a row opens the Form 4 filing.

**Short Interest.** Rows 91–93: `Short interest`, `% float`, and `Days to cover`, plus a settlement-date note. Until FINRA is approved ([#86](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/86)), the panel shows UnavailableState `FINRA short interest pending terms decision (#86)`.

## Keys

None. Hints: `5 financials · 11-60 holder filing · 61-89 Form 4`.

## API

```text
GET /api/fa/{id}/holders?quarter=2026Q3&limit=25 -> {rows: HolderRow[], quarter, as_of}
GET /api/fa/{id}/insiders?lookback=6M&kind=all  -> {rows: InsiderRow[], as_of}
GET /api/fa/{id}/short                          -> {short_interest: Val, pct_float: Val, days_to_cover: Val, settlement_date}
```

These are proposed in [#216](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/216), the same issue as FA, with data from [#84](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/84), [#85](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/85) and [#86](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/86).

## States

- **Refresh:** 1 h stale time.
- **Empty:** `No 13F holders found for 2026Q3` or `No Form 4 transactions in 6M`.
- **Non-US filer:** `non_us_filer` on every panel.

## Replaces

Nothing: the old UI has no ownership view.

## Wireframe

```text
<shell: AAPL US Equity · Ownership · 6) active>
┌Institutional Holders · SEC 13F · 2026Q3 ▾───────────────────────┐ ┌Insider Transactions · Form 4 · 6M ▾──────┐
│Holder               Shares   % Out  Value USD  Chg Shares Chg %  │ │Date  Insider  Role  Code   Shares  Price │
│11) [HOLDER]         [S]      [S]       [S]        [S]     [S]  │ │61) [date] [name] [role] S sale [S] [S]   │
│...                                                               │ └──────────────────────────────────────────┘
│13F filings lag quarter end by up to 45 days                      │ ┌Short Interest · FINRA ▾──────────────────┐
└──────────────────────────────────────────────────────────────────┘ │Unavailable · pending terms decision (#86)│
                                                                     └──────────────────────────────────────────┘
```
