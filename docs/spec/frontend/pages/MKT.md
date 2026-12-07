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

**Sectors.** Rows 31 onward. Columns: Sector, Chg %.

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
