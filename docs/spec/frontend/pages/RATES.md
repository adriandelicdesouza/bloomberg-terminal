# RATES: Rates and Curves

## Chrome

- **Context:** `US Rates`. **Function:** `Rates and Curves`.
- **Subtitle:** `UST CURVE · KEY POLICY AND MONEY-MARKET RATES`.
- **Strip:** the portfolio strip.

## Panels

The left column is `flex: 3 1 560px` and the right column is `flex: 2 1 320px`.

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `US Treasury Curve · Today vs 1W vs 1Y ▾` | left | `Compare with: 1W, 1M, 1Y, custom date…`, `Par / real (TIPS)` |
| 2 | `Key Rates and Spreads ▾` | right | — |

## Chart

A Curve chart for the UST par curve: Today (`chart.s1`, 2px), 1W ago (`chart.s2`, dashed), and 1Y ago (`chart.s3`). The tenor axis is sqrt-scaled, as in [charts.md](../charts.md#other-chart-specs).

- Legend: `■ Today  ┅ 1W ago  ■ 1Y ago · Source <source>`. The source is the one the API reports, Treasury Fiscal Data or FRED.
- Hover shows the tenor and all three yields.

## Tables

**Curve.** Rows 11–21, one per tenor: 1M, 3M, 6M, 1Y, 2Y, 3Y, 5Y, 7Y, 10Y, 20Y, 30Y. The API decides which tenors exist.

| Label | API field | Format | Align | Colour |
|---|---|---|---|---|
| Tenor | `tenor` | text | left | label |
| Yield | `yield` | `ratePct` | right | — |
| 1W Chg bp | `chg_1w_bp` | `bp` | right | sign |
| 1Y Chg bp | `chg_1y_bp` | `bp` | right | sign |

The rows are not links.

**Key Rates and Spreads.** Rows 31–40. These are the mockup's rows; the API returns the list.

| Row | Rate | Source |
|---|---|---|
| 31 | Fed funds target | FOMC |
| 32 | EFFR | NY Fed |
| 33 | SOFR | NY Fed |
| 34 | 2s10s | FRED T10Y2Y |
| 35 | 10Y breakeven | FRED T10YIE |
| 36 | 10Y TIPS real | FRED DFII10 |
| 37 | HY OAS | FRED BAMLH0A0HYM2 |
| 38 | IG OAS | FRED BAMLC0A0CM |
| 39 | BoC overnight | BoC Valet |
| 40 | ECB deposit | ECB |

| Label | API field | Format | Colour | Click |
|---|---|---|---|---|
| Rate | `label` | text | label | `ECO <series_id>` |
| Last | `value` | `ratePct`; spreads use `bp`; ranges print as `3.50-3.75` | — | — |
| Chg bp | `chg_bp` | `bp` | sign | — |
| Source | `source` | text | muted | — |

[06](../../06-frontend.md#rates-rates-and-curves) lists a Change column; the mockup does not, so `Chg bp` sits between Last and Source.

## Keys

`W`, `M` and `Y` set the comparison curve to 1W, 1M or 1Y. `0` resets. Hints: `W/M/Y compare · 31-40 open series in ECO · WIRP rate probabilities`.

## API

```text
GET /api/rates/curve?curve=ust_par&date=latest&compare=1W,1Y -> {curves: {name, date, points: {tenor, years, yield: Val}[]}[], rows: CurveRow[], source}
GET /api/rates/key -> {rows: {key, label, value: Val, chg_bp: Val, source, series_id}[], as_of}
```

These are in [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112) (rates), with data from [#78](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/78), [#79](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/79), [#75](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/75) and [#76](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/76). The shapes are proposed.

## States

- **Refresh:** 30 min stale time.
- **Comparison date missing:** that curve is omitted, and the legend says `1W ago: no curve stored`.
- **A single source down:** that row shows `stale` with its last value.

## Replaces

The vanilla macro page's rate cards (DGS2, DGS10, T10Y2Y, FEDFUNDS, the BoC rate).

## Wireframe

```text
[US Rates] ◀ 94) Back  95) Export  96) Settings                                     [ Rates and Curves ]
UST CURVE · KEY POLICY AND MONEY-MARKET RATES
┌US Treasury Curve · Today vs 1W vs 1Y ▾──────────────────────────┐ ┌Key Rates and Spreads ▾────────────────┐
│ 4.5 ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄ ___———‾‾‾                         │ │Rate              Last  Chg bp  Source │
│ 4.0 ┄┄┄┄┄┄┄┄┄┄┄┄___———‾‾‾                                        │ │31) Fed funds  3.50-3.75     0  FOMC   │
│ 1M 3M 6M 1Y 2Y 3Y 5Y 7Y 10Y 20Y 30Y                              │ │32) EFFR          [S]     [S]  NY Fed │
│■ Today ┅ 1W ago ■ 1Y ago · Source Treasury Fiscal Data           │ │...                                    │
│Tenor  Yield  1W Chg bp  1Y Chg bp                                │ └───────────────────────────────────────┘
│11) 1M  [S]      [S]        [S]                                   │
└──────────────────────────────────────────────────────────────────┘
```
