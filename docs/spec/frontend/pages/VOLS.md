# VOLS: Vol Screener

The rich/cheap table from SURF, across the whole universe, with sorting.

## Chrome

- **Context:** `Markets`. **Function:** `Vol Screener`.
- **Subtitle:** `RICH / CHEAP · UNIVERSE {N} NAMES · STORED {date}`.
- **Strip:** the portfolio strip.

## Panels

| # | Panel header | ▾ extra items |
|---|---|---|
| 1 | `Volatility Rich / Cheap · Universe {universe} ▾` | `Universe: all / holdings / watchlist / holdings + watchlist`, `Sort by…`, `Only Rich / Only Cheap` |

## Tables

The same columns as the SURF Rich/Cheap table ([SEC-SURF.md](SEC-SURF.md#bottom-row)), plus:

| Label | API field | Format | Sort |
|---|---|---|---|
| Last | `last` | `price` | — |
| Exp Move 1M | `exp_move_1m` | `pct` | yes |
| As of | `as_of` | date | yes |

- Rows 11–93, with `MORE`.
- The default sort is IVR descending.
- Clicking a row opens `<T> SURF`.
- Every column header except Symbol is sortable, by click or with `SORT <COL>` (a page-local word, e.g. `SORT IVR`).

## Keys

`R` (only Rich), `H` (only Cheap) and `A` (all). Hints: `R rich · H cheap · A all · SORT <COL> · 11-93 surface`.

## API

`GET /api/surface/richcheap?universe=all&sort=iv_rank:desc&limit=&cursor=` returns `{rows: RichCheapRow[], next, as_of}`. This is the same route as SURF ([#215](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/215)).

## States

- **Refresh:** 10 min stale time.
- **IV rank under 1Y of history:** `warming up` in IVR and IVP, sorted last.
- **No snapshots:** `No surfaces stored yet · first snapshot after 16:45`.

## Replaces

Nothing: this is a new page.

## Wireframe

```text
[Markets] ◀ 94) Back  95) Export  96) Settings                                       [  Vol Screener ]
RICH / CHEAP · UNIVERSE 34 NAMES · STORED 12/05
┌Volatility Rich / Cheap · Universe Holdings + Watchlist ▾────────────────────────────────────────────────┐
│Symbol   Last   IV30  IVR▼ IVP Rich/Cheap 30-90 25D Skew HV20  IV/HV Exp Move 1M  As of                    │
│11) SHOP 100.10 58.3%  82  88  Rich       +3.2   +0.6   44.0% 1.33   16.8%       12/05                    │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```
