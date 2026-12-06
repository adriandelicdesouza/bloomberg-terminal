# FX: FX Research

## Chrome

- **Context:** `EURUSD Curncy`. **Function:** `FX Research`.
- **Subtitle:** `DUKASCOPY 15M STORE · RESEARCH RULES UNCHANGED`.
- **Strip:** the portfolio strip.
- **Rule:** no P&L, no orders and no paper trading ([D11](../../01-decisions.md#d11)). The page is read-only.

## Panels

| # | Panel header | ▾ extra items |
|---|---|---|
| 1 | `EURUSD {bars} - EMA {n} / SMA {m} ▾` | `Bars: 15m / 1H / 4H / 1D`, `EMA period…`, `SMA period…`, `Range: 1W / 1M / 3M / 1Y` |
| 2 | `Research Ledger - Walk-Forward Runs ▾` | `Show sealed blocks` |
| 3 | `Data Store ▾` | — |

The mockup has panels 1 and 2. Panel 3 replaces the forex app's `/api/status` and `/api/meta` (coverage and last pull).

## Chart

A CandleChart with candles (up `chart.s5`, down `chart.s4`), EMA (`chart.s1`) and SMA (`chart.s3`). The x axis is time in America/Toronto, and the y axis is price, formatted with `fxRate`.

- The EMA and SMA series come from the API, which computes them from the stored bars. The browser does not compute moving averages.
- The default is 1H bars, EMA 20 and SMA 50, as the mockup shows.
- Hover shows `time O H L C EMA SMA`.

## Tables

**Research Ledger.** Rows 11–39, in ledger order.

| Label | API field | Format | Align | Colour |
|---|---|---|---|---|
| Run | `run_id` | text | left | label |
| Stage | `stage` | text | right | — |
| Test Block | `test_block` | `YYYY-MM to YYYY-MM` | right | — |
| Log Loss vs Base | `logloss_vs_base` | signed 4 dp, or `—` when not scored | right | — |
| Brier vs Base | `brier_vs_base` | signed 4 dp, or `—` | right | — |
| Status | `status` (`not scored yet`, `sealed`, `untouched`, `pass`, `fail`) | text | right | pass up, fail down, as words |
| Date | `recorded_at` | date | right | — |

The mockup has 5 columns and [06](../../06-frontend.md#fx-fx-research) has 6. The union is used. The ledger is append-only, so the table is read-only and has no sort.

**Data Store.** Rows 41–49: `First bar`, `Last bar`, `Bars stored`, `Gaps (repaired / open)`, `Last pull`, `Next pull`, `Source`.

## Keys

`B` cycles the bar size, `0` resets zoom. Hints: `B bars · 0 reset · 11-39 run detail`.

## API

```text
GET /api/fx/candles?pair=EURUSD&bars=1H&range=1M&ema=20&sma=50&max_points=5000 -> {bars: [t,o,h,l,c][], ema: [t,v][], sma: [t,v][], source, as_of}
GET /api/fx/ledger -> {rows: LedgerRow[], as_of}
GET /api/fx/status -> {first_bar, last_bar, bars, gaps_repaired, gaps_open, last_pull, next_pull, source}
```

These are proposed for [#96](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/96) (packages/forex). The API router is [#217](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/217).

## States

- **Refresh:** 60 s stale time, and every 5 min while FX is open.
- **Weekend:** a Banner `FX market closed · last bar Fri 17:00`.
- **Empty store:** `No bars stored yet`.

## Replaces

The forex-research app on `:8090`: the `/` chart (`chart.js`), `/research` (the ledger), `/api/status` and `/api/meta`. `paper`, `replay` and `backtest` are dropped ([D11](../../01-decisions.md#d11), [O8](../../01-decisions.md#o8)).

## Wireframe

```text
[EURUSD Curncy] ◀ 94) Back  95) Export  96) Settings                                    [  FX Research ]
DUKASCOPY 15M STORE · RESEARCH RULES UNCHANGED
┌EURUSD 1H - EMA 20 / SMA 50 ▾──────────────────────────────────────────────────────────────────────────────┐
│    ┃┃ ┃  ━━ EMA  ── SMA                                                                                   │
│  ┃┃  ┃┃┃┃     ┃┃                                                                                          │
└───────────────────────────────────────────────────────────────────────────────────────────────────────────┘
┌Research Ledger - Walk-Forward Runs ▾─────────────────────────────────┐ ┌Data Store ▾──────────────────────┐
│Run            Stage   Test Block          LL vs Base Brier Status Date│ │41) First bar  2017-01-02 00:00   │
│11) stage1-r01 stage1  2017-01 to 2017-06    —        —  not scored    │ │42) Last bar   2026-12-06 16:45   │
└──────────────────────────────────────────────────────────────────────┘ └──────────────────────────────────┘
```
