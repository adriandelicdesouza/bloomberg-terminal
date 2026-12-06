# Charts

One chart stack for every page ([D18](../01-decisions.md#d18)). Never TradingView or its libraries.

## Library

**Recommendation: Apache ECharts 5 plus echarts-gl** ([O3](../01-decisions.md#o3), still open; see [FQ2](open-questions.md#fq2)).

- Covers every chart in the mockup: lines, curves with a non-linear x axis, heatmaps, bars and histograms, candles, and the 3D surface (echarts-gl `surface` and `scatter3D`).
- One theming system and one hover model across 2D and 3D.
- Apache 2.0. Already listed in [O15](../01-decisions.md#o15).
- Tree-shakable through `echarts/core`, so pages import only the chart types they use.
- uPlot is lighter and faster for long time series but has no 3D; plotly (used by `nd_geometry` today) is heavy and its look is harder to match. Neither covers everything alone.

The design-system issue ([#116](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/116)) confirms the choice in its PR, as O3 says. Until then this spec assumes ECharts.

**Loading.** `echarts/core` with the line, bar, heatmap, candlestick and scatter charts is a lazy chunk loaded by the first page with a chart. `echarts-gl` is a separate lazy chunk loaded only by SURF 3.2. Pages without charts (HELP, TRD, JOBS) load neither.

## Theme

`app/web/src/charts/theme.ts` builds an ECharts theme object from [tokens.md](tokens.md) only:

| Element | Token |
|---|---|
| Background | transparent (panel is `bg.base`) |
| Text, tick labels | `chart.axis` #C8C8C8, `font.family`, 10px |
| Axis titles | `text.label`, 11px |
| Axis lines | `border.divider` |
| Split lines | `chart.grid`, dashed `[2, 3]` |
| Series colours | `chart.s1` … `chart.s5` in order |
| Tooltip | `bg.base`, 1px `border.panel`, `text.value` 12px, no shadow, no radius |
| Crosshair | `text.secondary`, 1px dashed |
| Legend | 11px, below the chart, left; swatch `■` for solid series, `┅` for dashed |
| Animation | off (`animation: false`) |

Every chart: `aria.enabled: true` with a `aria.label.description` set from the component's `ariaLabel`, plus the hidden data table described in [components.md](components.md#chart-wrappers).

## Interaction rules

- **Hover readout:** tooltip with the x value and each series' value, formatted with the page's formatter (the same strings as the tables). Values shown are the API's points; nothing is interpolated between points.
- **Crosshair:** vertical line on time series; both axes on curves.
- **Zoom:** time series support drag-to-zoom on x (`dataZoom` inside) and the ▾ menu ranges (`1M 3M 6M 1Y 5Y Max`), which change the query (`?range=`), not just the view, where the API supports ranges.
- **Reset:** `0` (page-local key) resets zoom and, on 3D, the camera. The KeyHints list it.
- **Keyboard:** charts are focusable (`tabindex=0`); Left/Right move the hover point through data points and announce the readout via an `aria-live` region; Esc leaves the chart (focus to the command line).
- **No financial derivation in the browser.** Moving averages, fitted curves, density, the ATM line, the extrapolation boundary and the legend range all come from the API.

## SURF 3D surface

Sub-tab `3.2` ([D19a](../01-decisions.md#d19a), [pages/SEC-SURF.md](pages/SEC-SURF.md)).

**Data** (`GET /api/surface/{id}?axis=mny|delta&exp=listed|tenors&side=mid&asof=live`):

```ts
interface SurfaceGrid {
  axis: "mny" | "delta";
  x: { key: string; label: string }[];          // "0.80".."1.20" → "80%".."120%", or "10P".."10C"
  y: { key: string; label: string; years: string; extrapolated: boolean }[];  // tenors or expiries
  z: Val<string>[][];                            // IV percent, [y][x]
  atm: { y: string; iv: string }[];              // ATM line points (x = 100% or 50D)
  quotes: { x: string; y: string; iv: string; side: string }[];  // raw quote IVs (dots)
  legend: { min: string; max: string };          // colour scale bounds
  fit: { model: "SVI" | "SSVI" | "raw"; arb_free: boolean; as_of: string; source: string };
  local_vol?: SurfaceGrid["z"];                  // Dupire, present only when arb_free
}
```

**Rendering:**

- Axes: x = moneyness (% of forward) or delta; y (depth) = tenor 1M–10Y or listed expiries; z = IV %. Axis titles `Moneyness` / `Delta`, `Tenor` / `Listed Expiry`, `IV %`.
- Surface coloured by IV with the ramp in [tokens.md](tokens.md#iv-colour-ramp-surf); `legend.min`/`max` from the API. Wireframe lines `#0A0A0A` at 0.5px.
- **ATM line:** `text.atm` #FFE7B0, 2.4px, label `ATM` at the far end.
- **Quote dots:** `chart.quoteDot`, radius 2, drawn with `scatter3D` at their own (x, y, iv). Toggle `Strikes` shows strike labels on hover.
- **Extrapolated region:** every grid row with `extrapolated: true` is drawn with `bg.extrapolated`, and a footnote `Shaded beyond last listed expiry = extrapolated` sits under the chart in `text.muted`. The legend has an `Extrapolated` swatch.
- **Hover point:** a ring marker (black fill, white 2px stroke) on the nearest grid node with label `3M ATM 23.9%` (tenor, x label, IV). Default hover is 3M ATM.
- **Floor:** a `bg.unavailable` plane under the surface.
- **Camera defaults:** orthographic-like perspective as in the mockup: `viewControl: {projection: "perspective", alpha: 25, beta: 40, distance: 200}`, x to the right, depth receding to the upper right. `0` resets to this. Rotation by drag; zoom by wheel is off (the panel is in a scrolling page), on with Shift+wheel.
- **Local Vol overlay:** toggle `Local Vol` replaces the surface heights with `local_vol` and changes the title to `Local Vol (Dupire)`. Disabled (`aria-disabled`, tooltip `Local vol needs an arbitrage-free fit`) when `fit.arb_free` is false or `local_vol` is absent.
- **Match Scales:** when on, the 3D legend bounds are used for the term and smile side charts' y axes too.
- **Unavailable:** if `z` is empty or the surface is unavailable, the panel shows UnavailableState with the API reason (e.g. `No chain snapshot stored yet`); the side panels render independently.

**Fallback when WebGL is unavailable:** the panel shows the 3.1 Vol Table heatmap with a Banner `3D view needs WebGL; showing the table`.

## Other chart specs

| Chart | Page | Type | x | y | Series | Empty state |
|---|---|---|---|---|---|---|
| UST curve | RATES | Curve | tenor, sqrt-scaled years, labels `1M 3M 6M 1Y 2Y 3Y 5Y 7Y 10Y 20Y 30Y` | yield % | Today `s1` 2px solid, 1W ago `s2` 1px dashed `4 3`, 1Y ago `s3` 1.2px | `No curve stored for <date>` |
| Implied path | WIRP | Line + dots | meeting date labels `MM/DD` | implied rate % | Implied `s1` 2px, dots r3; current target as first point | `No FOMC markets available` |
| Term structure | SURF | Curve | tenor sqrt-scaled `9D 30D 3M 6M 1Y 2Y` | ATM IV % | `s4` 1.6px | `No term structure` |
| IV vs HV | SURF | Line (time) | date, 1Y lookback | % | IV30 `s1`, HV20 `s3`, both 1px | `History starts at first stored snapshot` (always shown as a note) |
| EURUSD | FX | Candles + lines | time (15m/1H/4H/1D bars) | price | Candles up `s5` / down `s4`, EMA `s1`, SMA `s3` 1.2px | `No bars in range` |
| Price graph | GP | Line or candles | time, range from `?range=` | price | Price `s2`; optional volume bars below in `text.muted` | `No price history` |
| Series | ECO | Line or bar (per series frequency) | date | series unit | Value `s1`; vintage overlay `s3` dashed when a vintage is picked | `No observations` |
| Belief density | VAL | Density + band | value per share | density | Density `s1`, 10–90% band shaded `rgba(255,160,40,0.15)`, price marker white, fair value marker amber | `No belief run stored` |
| Vol table | SURF 3.1 | Heatmap | x axis labels | tenor/expiry | IV cells coloured by ramp, value text in each cell (`text.value` on dark cells, `text.onAmber` where the ramp lightness > 47%) | — |
| Skew history | SURF 3.5 | Line (time) | date | vol pts | 25D RR `s1`, 25D BF `s3` | as IV vs HV |
| Sparkline | WL, VOLS | Line, no axes | — | — | `s2` 1px | blank |

## Performance budgets

| Item | Budget |
|---|---|
| Points per time series | ≤ 5,000 rendered; the API downsamples above this (`?max_points=`), the browser never resamples |
| Series per chart | ≤ 6 |
| Surface grid | ≤ 60 × 40 nodes (x × y); quote dots ≤ 2,000 |
| Heatmap cells | ≤ 2,400 |
| First render of a 2D chart after data arrives | ≤ 100 ms on the reference machine (mid-range laptop, Chrome) |
| SURF 3.2 first render | ≤ 500 ms including echarts-gl chunk from cache |
| Chart chunk sizes (gzip) | ECharts core + used charts ≤ 350 kB; echarts-gl ≤ 300 kB (see [testing.md](testing.md#bundle-size-budget)) |
