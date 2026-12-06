# ECO: Economic Data

The mockup has no design for this page. Two views: dashboards (`ECO`) and a single series (`ECO <SERIES_ID>`).

## Chrome

- **Context:** `Economics`. **Function:** `Economic Data`.
- **Subtitle:**
  - Dashboards: `DASHBOARDS · INFLATION · LABOUR · GROWTH · ENERGY · CANADA`.
  - Series: `{SERIES_ID} · {title} · {units} · {frequency}`.
- **Strip:** the portfolio strip.
- **Tabs** (dashboards view): `1) Inflation 2) Labour 3) Growth 4) Energy 5) Canada 6) Markets`. These group series from [D7a](../../01-decisions.md). Each tab is a FunctionTab with URL `/ECO?tab=n`.

## Dashboards view

| # | Panel header | ▾ extra items |
|---|---|---|
| 1 | `{Group} Indicators ▾` | `Show vintages column` |

**Indicators table.** Rows 11–93.

| Label | API field | Format | Align | Sort | Colour | Click |
|---|---|---|---|---|---|---|
| Series | `title` | text | left | yes | label | `ECO <series_id>` |
| ID | `series_id` | text | right | yes | muted | — |
| Last | `last` | per the series `format` (`pct`, `count`, `ratePct`, `price`) | right | — | — | — |
| Prev | `prev` | same | right | — | — | — |
| Chg | `chg` | signed, same format | right | yes | sign | — |
| Period | `period` (e.g. `2026-10`, `2026Q3`) | text | right | yes | — | — |
| Released | `released_at` | date | right | yes | — | — |
| Freq | `frequency` | `D W M Q A` | right | yes | — | — |
| Source | `source` | text | right | yes | muted | — |
| Trend | `spark` | Sparkline (last 24 points) | — | — | — | — |

## Series view (`ECO CPIAUCSL`)

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `{SERIES_ID} · {title} ▾` | left (`flex: 3 1 640px`) | `Range: 1Y / 5Y / 10Y / Max`, `Transform: level / YoY % / MoM %` (the API applies transforms), `Vintage…` |
| 2 | `Series Info ▾` | right (`flex: 2 1 320px`) | `Open source page` |
| 3 | `Observations ▾` | left, under 1 | — |
| 4 | `Vintages (ALFRED) ▾` | right, under 2 | — |

- **Chart:** LineChart, or bars for quarterly growth series (the API's `chart_hint`). The value is in `chart.s1`. When a vintage is picked, it overlays in `chart.s3` dashed, with the legend `■ latest ┅ vintage 2026-03-14`.
- **Series Info.** Rows 11–19: `Title`, `Units`, `Frequency`, `Seasonal adjustment`, `Source`, `Last updated`, `Next release` (if known), `Notes`.
- **Observations.** Rows 21–93, newest first, with `MORE`: Date | Value | Chg | Vintage.
- **Vintages.** Rows not numbered: Vintage date | Value at that vintage for the selected date | Revision. Shown only for ALFRED series. Others show `No vintages for this source`.

## Keys

- Dashboards: `1`–`6` open the tabs.
- Series: `R` cycles the range, `V` opens the vintage picker, `0` resets zoom.
- Hints: `ECO <SERIES> opens a series · 1-6 groups · 11-93 open a series`.

## API

```text
GET /api/econ/dashboards                      -> {groups: {key, label, series_ids: string[]}[]}
GET /api/econ/dashboards/{group}              -> {rows: IndicatorRow[], as_of}
GET /api/econ/series/{id}                     -> {series_id, title, units, frequency, seasonal_adjustment, source, last_updated, next_release, notes, format, chart_hint}
GET /api/econ/series/{id}/observations?range=&transform=&vintage=&max_points= -> {points: [date, Val][], vintage?: string}
GET /api/econ/series/{id}/vintages            -> {vintages: string[]} | 404 for non-ALFRED
```

These are in [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112) (econ), built on [#77](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/77) (economics layer) and adapters #75, #76, #80, #81 and #82. The shapes are proposed.

## States

- **Refresh:** 1 h stale time.
- **Unknown series:** `No series X in the registry`, shown as a message, and the page stays on the dashboards.
- **Source down:** rows show `stale` with their last value.

## Replaces

The vanilla macro page (`/api/macro`): the FRED and BoC indicator cards and their charts.

## Wireframe

```text
[Economics] ◀ 94) Back  95) Export  96) Settings                                      [ Economic Data ]
DASHBOARDS · INFLATION · LABOUR · GROWTH · ENERGY · CANADA
[1) Inflation][2) Labour][3) Growth][4) Energy][5) Canada][6) Markets]
┌Inflation Indicators ▾───────────────────────────────────────────────────────────────────────────────────┐
│Series                       ID         Last    Prev    Chg   Period  Released   Freq  Source  Trend      │
│11) CPI all items            CPIAUCSL   [S]     [S]     [S]   2026-10 2026-11-13  M    FRED    ╱‾╲╱‾      │
│12) Core PCE price index     PCEPILFE   [S]     [S]     [S]   2026-10 2026-11-26  M    FRED    ‾╲╱‾       │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```
