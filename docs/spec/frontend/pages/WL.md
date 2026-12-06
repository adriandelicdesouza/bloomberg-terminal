# WL: Watchlist

The mockup does not design this page. The layout follows the same panel and table conventions.

## Chrome

- **Context:** `Portfolio USD`. **Function:** `Watchlist`.
- **Subtitle:** `<N> NAMES · DAILY REVALUE AND SURFACE SNAPSHOT INCLUDED` (D19a.5 says the watchlist is in the daily universe).
- **Strip:** the portfolio strip.

## Commands

- `WL`: open the page.
- `WL ADD <TICKER> [TAG…]`: add a name, resolving the ticker first.
- `WL DEL <TICKER>`: remove a name. Asks for confirmation by typing `Y`.
- `WL TAG <TICKER> <TAG>`: add a tag to a name.

## Panels

| # | Panel header | ▾ extra items |
|---|---|---|
| 1 | `Watchlist ▾` | `Filter by tag…`, `Sort by…` |
| 2 | `Add ▾` | — |

The Add panel is a one-line form: `1) Security`, `2) Tags`, `3) Add`. It does the same as `WL ADD`.

## Tables

**Watchlist.** Rows 11–93.

| Label | API field | Format | Align | Sort | Colour | Click |
|---|---|---|---|---|---|---|
| Security | `display_name` | text | left | yes | label | `<TICKER>` |
| Tags | `tags` | comma list | left | yes | — | `WL` filtered by that tag |
| Last | `last` | `price` | right | — | stale badge | — |
| Day | `day_pct` | `pctChg` | right | yes | sign | — |
| 1M | `spark_1m` | Sparkline | — | — | — | — |
| FV Gap | `fv_gap_pct` | `pctChg` | right | yes | — | `<TICKER> VAL` |
| IV30 | `iv30` | `pct` | right | yes | — | `<TICKER> SURF` |
| IVR | `iv_rank` | integer | right | yes | warming_up allowed | — |
| Signal | `verdict` | text | right | yes | flag: LONG up, SHORT down, NEUTRAL plain | `<TICKER> VAL` |
| Added | `added_at` | `YYYY-MM-DD` | right | yes | — | — |

## Keys

`DEL` with a focused row number asks to remove that row, for example `DEL 12` (page-local word command). Hints: `WL ADD <T> · WL DEL <T> · 11-93 open a row`.

## API

```text
GET    /api/wl                    -> {rows: WatchRow[], as_of}
POST   /api/wl  body {instrument, tags[]} -> WatchRow
DELETE /api/wl/{instrument_id}
PUT    /api/wl/{instrument_id}/tags body {tags[]}
```

These are proposed for [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112). The schema already has a watchlist table ([#70](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/70)).

## States

- **Refresh:** 60 s stale time. Adding and removing names update the list optimistically and roll back if the server returns an error.
- **Empty:** `Watchlist is empty · type WL ADD <TICKER>`.
- **Unavailable metrics:** each cell shows its own state. A new name shows `warming up` for IVR.

## Replaces

Nothing: the old UI has no watchlist. Today the signals universe file plays that role.

## Wireframe

```text
[Portfolio USD] ◀ 94) Back  95) Export  96) Settings                                     [      Watchlist ]
12 NAMES · DAILY REVALUE AND SURFACE SNAPSHOT INCLUDED
┌Add ▾──────────────────────────────────────────────┐
│1) Security [      ]  2) Tags [         ]  [3) Add]│
└───────────────────────────────────────────────────┘
┌Watchlist ▾──────────────────────────────────────────────────────────────────────────────────────────────┐
│Security     Tags        Last     Day   1M      FV Gap  IV30  IVR  Signal   Added                        │
│11) NVDA     ai, semis  142.10  -1.20%  ╱╲╱‾  -12.40%  47.9%   28  NEUTRAL  2026-11-02                  │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```
