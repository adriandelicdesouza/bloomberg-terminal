# MKT: Market Overview

Added under [FQ9(a)](../open-questions.md#fq9) (approved): a global code for the vanilla market overview, which had no M3 page.

## Chrome

- **Context:** `Markets`. **Function:** `Market Overview`.
- **Subtitle:** none.
- **Strip:** the portfolio strip.

## Panels

| # | Panel header | Column |
|---|---|---|
| 1 | `Indices` | left |
| 2 | `Sectors` | left |
| 3 | `Movers` | right |

## Tables

**Indices.** Rows 11 onward. Columns: Index, Last (`price`), Chg % (`pctChg`, signed, coloured).

**Movers.** Rows 21 onward, gainers then losers as the API orders them. Columns: Symbol, Name, Chg %.

**Sectors.** Rows 31 onward. Columns: Sector, Chg %. Each sector is the return of its SPDR sector ETF (XLK, XLF, XLV, XLE, XLY, XLP, XLI, XLB, XLU, XLRE, XLC), labelled with the ETF symbol. The sector ETFs are not listed as movers.

**Indices sources (#661).** S&P 500 (`^GSPC`), NASDAQ Composite (`^IXIC`), S&P/TSX Composite (`^GSPTSE`) and Bitcoin (`BTC-USD`) come from their stored daily closes, fetched by the price job through the existing Yahoo (yfinance) adapter, which the owner chose for this use. FRED's S&P 500 series is not used: its terms prohibit reproduction without S&P Dow Jones Indices' permission. Each value carries its source and as-of date. A row with no stored close, or one close only, shows `n/a` with its reason.

Numbers come only from the API. Each value is a `Val`: a value that is not ok shows `n/a` with its reason, and is never formatted.

## API

```text
GET /api/market/overview -> Val<{indices: IndexRow[], movers: MoverRow[], sectors: SectorRow[]}>
```

Depends on the overview route, which the API track builds. Until it exists the page shows `Unavailable` with the API reason.

## States

- **Loading:** shown after 300 ms.
- **API down:** `Unavailable · API unreachable`.
- **Warming up / stale:** as in the shared states.

## Ticker strip

A single line across the top of the page (#225): each index from the `indices` list, as `name last change%`. It reads the same overview body and shows the same Vals: a value that is not ok shows `n/a` with its reason, and a failed load shows its reason in place of the strip. Nothing is calculated in the browser.

## Not in this page yet

Any click-through to ECO or security pages.
