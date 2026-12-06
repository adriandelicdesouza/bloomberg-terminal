# Design tokens

Source of truth for `app/web/src/theme/tokens.ts`. The values come from the approved mockup ([design/terminal-mockup.dc.html](../design/terminal-mockup.dc.html)) and [D16](../01-decisions.md#d16). The code exports exactly these names; components never use a raw hex value.

```ts
// app/web/src/theme/tokens.ts (shape)
export const color = { bg: {...}, text: {...}, border: {...}, chart: {...} } as const;
export const font = {...}; export const space = {...}; export const z = {...};
export const ivRamp = [...];
```

A CSS file (`app/web/src/theme/tokens.css`) mirrors the same tokens as custom properties (`--bg-base`, `--text-label`, ...). A unit test checks that the TS and CSS values are identical.

## Colour

### Backgrounds

| Token | Hex | Used for |
|---|---|---|
| `bg.base` | `#000000` | Page, panels, command line, strips, table body |
| `bg.panelHeader` | `#FFA028` | Amber panel header bar |
| `bg.contextBlock` | `#FFA028` | Left block of the title bar |
| `bg.functionBlock` | `#C8102E` | Red function block, right of the title bar |
| `bg.titleBar` | `#1E1E1E` | Title bar strip, key-hint bars under charts |
| `bg.tableHeader` | `#2B2B2B` | `<th>` cells |
| `bg.tab` | `#2B2B2B` | Inactive function tab and sub-tab |
| `bg.tabActive` | `#5A5A5A` | Active function tab and sub-tab |
| `bg.input` | `#1E1E1E` | Form inputs and selects (TRD, calculator) |
| `bg.rowHover` | `#1A1A1A` | Table row hover and keyboard-focused row |
| `bg.unavailable` | `#151515` | Fill of a panel body or chart area in the unavailable state; the 3D surface floor |
| `bg.extrapolated` | `#3A3A3A` | Surface quads and table cells past the last listed expiry |

### Text

| Token | Hex | Used for |
|---|---|---|
| `text.value` | `#FFFFFF` | Values, table cells, command line text |
| `text.label` | `#FFA028` | Labels, `NN)` row numbers, first table column, links, axis titles |
| `text.linkHover` | `#FFD08A` | Link hover |
| `text.onAmber` | `#000000` | Text on panel headers and the context block (bold) |
| `text.onFunction` | `#FFFFFF` | Text on the red function block (bold) |
| `text.up` | `#2EE85A` | Positive change. Always paired with `+` or `↑` |
| `text.down` | `#FF3B3B` | Negative change. Always paired with `-` or `↓` |
| `text.message` | `#FF5A4E` | Command-line message area, warnings in panels (e.g. near stop-loss) |
| `text.warning` | `#FFD23F` | `stale` badge text, `venue_gap` flag |
| `text.secondary` | `#C8C8C8` | Inactive tab text, `94) Back`, chart axis tick labels, unchecked toggles |
| `text.action` | `#9A9A9A` | `95) Export`, `96) Settings`, AI narrative placeholder |
| `text.muted` | `#8C8C8C` | Notes, sources, as-of stamps, `SAMPLE DATA`, status bar, unavailable reason text |
| `text.atm` | `#FFE7B0` | ATM line and its label on SURF |

### Borders and lines

| Token | Hex | Used for |
|---|---|---|
| `border.divider` | `#333333` | Command line bottom, status bar top, chart grid lines (dashed `2 3`) |
| `border.panel` | `#2B2B2B` | 1px outline around chart panels |
| `border.input` | `#444444` | Form inputs |
| `border.focus` | `#FFA028` | Focus ring: `outline: 1px solid`, offset 0 on inputs, 1px on buttons, links and rows |

### Chart series

Fixed order. A chart with more series than this needs a legend with line styles as well (solid, dashed `4 3`, dotted `1 2`).

| Token | Hex | Default role |
|---|---|---|
| `chart.s1` | `#FFA028` | Primary series (today's curve, IV30, implied path, EMA) |
| `chart.s2` | `#FFFFFF` | Price line; comparison series drawn dashed (1W ago) |
| `chart.s3` | `#3FA9F5` | Secondary series (HV20, 1Y ago, SMA) |
| `chart.s4` | `#FF3B3B` | Term structure line (mockup), down series |
| `chart.s5` | `#2EE85A` | Up series |
| `chart.grid` | `#333333` | Grid lines, dashed `2 3` |
| `chart.axis` | `#C8C8C8` | Tick labels |
| `chart.quoteDot` | `#FFFFFF` | Raw quote dots on SURF, radius 2 |

## IV colour ramp (SURF)

Green to red by IV level, from the mockup: `hsl(h, 95%, l)` with `t = clamp((iv - lo) / (hi - lo), 0, 1)`, `h = 115 - 115·t`, `l = 42 + 8·t`. `lo` and `hi` come from the API response (`legend.min`, `legend.max`); with Match Scales on, every chart on the page uses the same `lo`/`hi`. The browser only maps a value the API returned to a colour; it computes no IV.

Six legend stops, top to bottom (mockup `lo = 20`, `hi = 50`):

| Stop | Colour |
|---|---|
| `hi` | `hsl(0,95%,50%)` |
| 80% | `hsl(23,95%,48%)` |
| 60% | `hsl(46,95%,47%)` |
| 40% | `hsl(69,95%,45%)` |
| 20% | `hsl(92,95%,44%)` |
| `lo` | `hsl(115,95%,42%)` |

The legend shows the numeric IV next to each stop (`50%`, `44%`, ...), so colour is never the only cue. Extrapolated quads use `bg.extrapolated` regardless of IV, and the legend adds a `bg.extrapolated` swatch labelled `Extrapolated`.

## Type

| Token | Value |
|---|---|
| `font.family` | `'Roboto Mono', ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace` (self-hosted woff2, see [FQ3](open-questions.md#fq3)) |
| `font.weight.regular` / `medium` / `bold` | 400 / 500 / 700 |
| `font.size.xs` | 11px: status bar, footnotes, legends |
| `font.size.sm` | 12px: tabs, `<th>`, control row, key hints |
| `font.size.md` | 13px: body, table cells, subtitle (base size) |
| `font.size.lg` | 14px: title bar, quote strip line 2 |
| `font.size.cmd` | 15px: command line (medium, upper-cased) |
| `font.size.xl` | 17px: quote strip line 1 (bold) |
| `lineHeight.base` | 1.35 |
| `lineHeight.tight` | 1.2 (tables) |
| `fontVariantNumeric` | `tabular-nums` on every numeric cell |

## Spacing, borders, radii

| Token | Value | Used for |
|---|---|---|
| `space.0` | 0 | |
| `space.1` | 1px | Table cell vertical padding, panel header vertical padding |
| `space.2` | 2px | Tab gap, strip vertical padding, `<th>` vertical padding |
| `space.3` | 4px | Page body vertical padding, control row gap |
| `space.4` | 6px | Panel header horizontal padding |
| `space.5` | 8px | Page horizontal padding, gap between panels, table cell horizontal padding |
| `space.6` | 12px | Tab horizontal padding |
| `space.7` | 14px | Strip item gap, title-bar action padding |
| `space.8` | 16px | Control row item gap |
| `radius` | 0 | Everything. No rounded corners |
| `borderWidth` | 1px | |

## Layout

| Token | Value |
|---|---|
| `layout.minWidth` | 1280px. The supported desktop minimum ([FQ4](open-questions.md#fq4)). Design target 1440×900 (the mockup's preview size) |
| `layout.stackBelow` | Panels use flex-wrap with the mockup's basis values (`flex: 3 1 560px` / `2 1 380px`), so below about 960px they stack in one column. Nothing is hidden and nothing overlaps |
| `layout.panelGap` | 8px |
| `layout.functionBlockMinWidth` | 220px |

## Z-layers

| Token | Value | Used for |
|---|---|---|
| `z.base` | 0 | Page |
| `z.sticky` | 10 | Sticky table headers |
| `z.chartOverlay` | 20 | Chart hover readout |
| `z.menu` | 30 | Panel ▾ menu |
| `z.banner` | 40 | Banners (top of body) |
| `z.toast` | 50 | Toasts |

## Contrast table

WCAG 2.x relative-luminance ratios. Every **allowed** pair must be at least 4.5:1, and the contrast test (`app/web/src/theme/contrast.test.ts`) enumerates exactly this table. A component may not put a text token on a background not listed with it here.

| Text | Background | Ratio |
|---|---|---|
| `text.value` #FFFFFF | `bg.base` #000000 | 21.00:1 |
| `text.label` #FFA028 | `bg.base` | 10.31:1 |
| `text.up` #2EE85A | `bg.base` | 12.81:1 |
| `text.down` #FF3B3B | `bg.base` | 5.94:1 |
| `text.message` #FF5A4E | `bg.base` | 6.82:1 |
| `text.warning` #FFD23F | `bg.base` | 14.54:1 |
| `text.secondary` #C8C8C8 | `bg.base` | 12.55:1 |
| `text.action` #9A9A9A | `bg.base` | 7.46:1 |
| `text.muted` #8C8C8C | `bg.base` | 6.25:1 |
| `text.linkHover` #FFD08A | `bg.base` | 14.64:1 |
| `text.atm` #FFE7B0 | `bg.base` | 17.31:1 |
| `chart.s3` #3FA9F5 (legend text) | `bg.base` | 8.21:1 |
| `text.onAmber` #000000 | `bg.panelHeader` / `bg.contextBlock` #FFA028 | 10.31:1 |
| `text.onFunction` #FFFFFF | `bg.functionBlock` #C8102E | 5.88:1 |
| `text.value` | `bg.titleBar` #1E1E1E | 16.67:1 |
| `text.label` | `bg.titleBar` | 8.19:1 |
| `text.secondary` | `bg.titleBar` | 9.96:1 |
| `text.action` | `bg.titleBar` | 5.92:1 |
| `text.muted` | `bg.titleBar` | 4.96:1 |
| `text.up` | `bg.titleBar` | 10.17:1 |
| `text.down` | `bg.titleBar` | 4.72:1 |
| `text.value` | `bg.tableHeader` #2B2B2B | 14.16:1 |
| `text.label` | `bg.tableHeader` | 6.95:1 |
| `text.secondary` (`text.tab`) | `bg.tableHeader` / `bg.tab` #2B2B2B | 8.46:1 |
| `text.up` | `bg.tableHeader` | 8.63:1 |
| `text.value` (`text.tabActive`) | `bg.tabActive` #5A5A5A | 6.90:1 |
| `text.value` | `bg.input` #1E1E1E | 16.67:1 |
| `text.label` | `bg.input` | 8.19:1 |
| `text.value` | `bg.rowHover` #1A1A1A | 17.40:1 |
| `text.label` | `bg.rowHover` | 8.55:1 |
| `text.muted` | `bg.rowHover` | 5.18:1 |
| `text.muted` | `bg.unavailable` #151515 | 5.43:1 |
| `text.value` | `bg.extrapolated` #3A3A3A | 11.37:1 |
| `text.secondary` | `bg.extrapolated` | 6.80:1 |

**Forbidden pairs** (below 4.5:1; the test asserts they stay unused by checking component style maps):

| Text | Background | Ratio |
|---|---|---|
| `text.down` | `bg.tableHeader` | 4.01:1 |
| `text.muted` | `bg.tableHeader` | 4.21:1 |
| `text.muted` | `bg.extrapolated` | 3.38:1 |

Non-text UI (focus ring, chart lines) needs 3:1 against its neighbour (WCAG 1.4.11). `border.focus` on `bg.base` is 10.31:1. `chart.grid` #333 is decorative and exempt.
