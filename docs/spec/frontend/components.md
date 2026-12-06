# Component inventory

Every page is built from these components. They live in `app/web/src/design/` (presentational) and `app/web/src/shell/` (chrome), with chart wrappers in `app/web/src/charts/`. Colours, sizes and spacing come from [tokens.md](tokens.md) only. Each component has a catalogue entry ([testing.md](testing.md#component-catalogue)) for every state listed below, using fixtures labelled `SAMPLE DATA`.

## Shared state model

Every data-bearing component takes a `Val<T>` or a query result ([state-and-data.md](state-and-data.md#the-tagged-union-value-type)) and renders these states the same way everywhere:

| State | Trigger | Rendering |
|---|---|---|
| `default` | `status: "ok"` | Value in `text.value` |
| `loading` | Query pending, no cached data | Panel body shows `Loading…` in `text.muted` after 300 ms (no spinner, no layout shift: rows keep their height). Before 300 ms, nothing |
| `unavailable` | `status: "unavailable"` | Cell: `n/a` in `text.muted`, with `title` and `aria-describedby` giving the reason. Panel: [UnavailableState](#emptystate-and-unavailablestate) |
| `warming_up` | `status: "warming_up"` | Cell: `warming up` in `text.muted`, reason in tooltip (e.g. "IV rank needs 1Y of history; 37 days stored") |
| `stale` | `status: "stale"` or data-quality flag `stale` | Value shown in `text.value` plus a `STALE` badge (`text.warning`, bold, 11px). Reason and as-of in tooltip |
| `error` | Request failed (network, 5xx) | Panel: `Request failed: <HTTP status or "network">. Retrying in Ns.` in `text.message`, with the last good data kept and marked stale if present |
| `focus` | Keyboard focus | `border.focus` outline |
| `active` | Selected tab, toggle on | Tab: `bg.tabActive`; toggle: `☑` |
| `disabled` | Action not allowed (e.g. write without token over the tunnel) | `text.muted`, `aria-disabled="true"`, still focusable, tooltip says why |

Tooltips are `title` plus a visually hidden description for screen readers. No hover-only information: everything in a tooltip is also reachable by focus.

---

## Shell

### CommandLine

- **Purpose:** the only global navigation ([D17](../01-decisions.md#d17)). Spec: [commands.md](commands.md).
- **Props:** `value`, `onChange`, `onRun(line)`, `onEscape()`.
- **Rendering:** `>` label in `text.label` bold, then a full-width `<input>` (15px medium, upper-cased by CSS and by the parser), no placeholder, `autocomplete="off"`, `spellcheck="false"`, `aria-label="Terminal command line"`. Message area to its right ([MessageArea](#messagearea)).
- **States:** default, focus.
- **Keyboard:** Enter runs; Esc clears a non-empty line, and on an empty line goes back. Up/Down arrows recall previous lines typed this session (max 50; this is command recall, not autocomplete). The line is focused on load and after every navigation. A printable key pressed while focus is on the page body (not in another input) is sent to the command line ([commands.md](commands.md#focus)).
- **A11y:** `<label for>` association; the message area is `aria-live="polite"`.

### MessageArea

- **Purpose:** one-line feedback from the parser (errors, "planned" notices, write confirmations).
- **Props:** `message: {text, kind: "error" | "info"} | null`.
- **Rendering:** `text.message` for errors, `text.muted` for info. Cleared on the next navigation or keystroke in the command line.
- **A11y:** `role="status"`, `aria-live="polite"`.

### TitleBar

- **Purpose:** context, the numbered menu actions, and the function name.
- **Props:** `context: string` (e.g. `AAPL US Equity`), `fn: string` (e.g. `Valuation`), `onBack`, `onExport`, `onSettings`, `exportAvailable: boolean`.
- **Rendering:** row on `bg.titleBar`, 14px. Left: context block (`bg.contextBlock`, `text.onAmber`, bold, padding 2px 10px). Then three `<button>`s: `◀ 94) Back` (`text.secondary`), `95) Export`, `96) Settings` (`text.action`). Right (margin-left auto): function block (`bg.functionBlock`, `text.onFunction`, bold, min-width 220px, right-aligned).
- **States:** `95) Export` is `disabled` when the page has no exportable table.
- **Keyboard:** the buttons dispatch `94`, `95`, `96` exactly as typed.
- **A11y:** `<header>` landmark; the function block is the page `<h1>`.

### Subtitle

- **Props:** `text: string`.
- **Rendering:** amber bold 13px line, padding 1px 8px. Upper case for system pages (`MAIN ACCOUNT · BASE CCY USD`), company name plus identifier on security pages (`APPLE INC   CIK 0000320193`).
- **States:** default; on a security page whose name is not yet resolved: `[resolving…]` in `text.muted`; unknown name: the ticker alone.

### QuoteStrip

- **Purpose:** two-line security quote on every security page ([D16](../01-decisions.md#d16)).
- **Props:** `quote: Val<Quote>` from `GET /api/instruments/{id}/quote`.
- **Line 1** (17px bold): `{ticker} {exchangeCode}`, currency symbol in `text.label`, [ValueCell](#valuecell) arrow + last, change (signed), then medium weight: bid/ask with venue letters `N231.38/231.42N`, size `3x5`.
- **Line 2** (14px): arrow, `At` time + delay letter (`d` delayed, `e` end-of-day), `Vol`, `O`, `H`, `L`, `Val` (traded value, abbreviated `11.153B`). Labels in `text.label`.
- **Rule:** quotes are delayed or EOD and say so; never labelled real-time. Missing bid/ask or size render `n/a`, never a dash pretending to be a value.
- **States:** default, loading (labels shown, values blank), unavailable (line 1 shows the ticker and `Quote unavailable: <reason>`), stale (badge after the time).
- **A11y:** `<section aria-label="Quote">`; arrows have text equivalents (`aria-label="up 1.84"`).

### PortfolioStrip

- **Purpose:** the strip on non-security pages.
- **Props:** `summary: Val<PortfolioSummary>` from `GET /api/pf/summary`.
- **Line 1:** `PORT`, `USD` (label), NAV, arrow + day P&L, day %.
- **Line 2:** `At`, `Tot P&L`, `Cash`, `Pos`, then key rates the API includes (default `EURUSD`, `UST10`).
- **States:** as QuoteStrip. An empty portfolio shows `PORT USD 0` and `No positions`.

### FunctionTabs and SubTabs

- **Purpose:** numbered tabs inside a function only (security tabs `1)`–`6)`, SURF sub-tabs `3.1)`–`3.8)`, PORT tabs if [FQ9](open-questions.md#fq9) is approved).
- **Props:** `tabs: {number: string, label: string, code: string}[]`, `active: string`.
- **Rendering:** `<nav aria-label="Function tabs">` with `<a href>` items (real URLs, so middle-click and copy-link work), 12px, padding 1px 12px, gap 2px. Inactive `bg.tab`/`text.secondary`, active `bg.tabActive`/`text.value`, `aria-current="page"`.
- **Keyboard:** typing the number in the command line; Tab key moves through them; Enter activates. Click dispatches the number string.

### Panel

- **Purpose:** the amber-headed container for every block of content.
- **Props:** `title: string`, `menu?: MenuItem[]`, `exportId?: string` (registers the panel's table for `95) Export`), `state`, `children`, `flex?: string`.
- **Rendering:** header bar `bg.panelHeader`, `text.onAmber`, bold, padding 1px 6px, ending with `▾`. Body on `bg.base`; chart panels also get a 1px `border.panel` outline.
- **▾ menu:** a `<button aria-haspopup="menu">` on the ▾. Items are commands (e.g. `Export CSV`, `Columns…`, `Show source`, `Lookback 1Y / 2Y / 5Y`). Each item dispatches a command string; arrow keys move, Enter selects, Esc closes and returns focus to ▾. Item lists per panel are in each page file.
- **States:** all shared states; `unavailable` replaces the body with [UnavailableState](#emptystate-and-unavailablestate) but keeps the header.
- **A11y:** `<section aria-labelledby>`; header text is an `<h2>`.

### NumberedRow

- **Purpose:** a row whose first cell is `NN) Label`, clickable and addressable by typing `NN`.
- **Props:** `n: number`, `label: string`, `command?: string` (what typing `NN` or clicking does), `children` (remaining cells).
- **Rendering:** first cell `text.label`, `NN) ` prefix. When `command` is set, the first cell is an `<a href>` whose URL is the target route.
- **Registration:** rows register their number with the page's row map ([commands.md](commands.md#numbered-rows)), so `NN` resolves only to rows visible on the current page/tab.
- **Keyboard:** Enter on a focused row link navigates; typing `NN` does the same.

### DataTable

- **Purpose:** every tabular display.
- **Props:** `columns: Column[]`, `rows`, `rowNumberStart?: number`, `rowCommand?: (row) => string`, `sort?: {key, dir}`, `onSort?`, `exportName?`, `stickyHeader?: boolean`, `caption: string` (visually hidden).
- **Column:** `{key, label, field, format, align: "left" | "right", sortable, colour?: "sign" | "flag" | "none", link?: (row) => string, width?}`. `format` is one of the formatters in [state-and-data.md](state-and-data.md#number-and-date-formatting).
- **Rendering:** real `<table>`, `<thead>` with `<th scope="col">` on `bg.tableHeader` (12px, medium, white, right-aligned except the first column), body cells 13px, `tabular-nums`, right-aligned except the first (left, `text.label`). `white-space: nowrap`; the panel scrolls horizontally (`overflow-x: auto`) rather than wrapping.
- **Sorting:** only where the page file marks a column sortable. Click on `<th>` or the ▾ menu `Sort by…`. Sorting is a re-ordering of rows the API returned; values are compared by their decimal string parsed for ordering only (never shown or re-derived). `aria-sort` on the active column. Row numbers stay attached to rows (they identify the row, not its position) unless the page says otherwise.
- **Colour rules:** `sign`: `text.up` when the API value's sign is `+`, `text.down` when `-`, `text.value` for zero, and the formatter always prints the sign or arrow. `flag`: a named data-quality flag picks the colour (e.g. `venue_gap` → `text.warning`, `Rich` → `text.down`, `Cheap` → `text.up`), with the word always printed.
- **Virtualisation:** none below 500 rows. At 500+ rows the table renders the first 500 and a footer `Showing 500 of N · type MORE` (`MORE` is page-local and appends 500). See [FQ6](open-questions.md#fq6).
- **States:** shared states per cell and per table. Empty: one row spanning all columns with the page's empty message in `text.muted`.

### ValueCell

- **Purpose:** one formatted value with sign/arrow, colour and status.
- **Props:** `value: Val<string>`, `format`, `signed?: boolean`, `arrow?: boolean`, `colour?: "sign" | "none"`.
- **Rendering:** formatted string from the API decimal; `↑`/`↓` when `arrow`; colour per sign. Unavailable → `n/a` (muted) with reason. Stale → value + `STALE` badge.
- **A11y:** sign is always textual; arrows have `aria-hidden` and the cell has the full text (`up 1.84`).

### KeyHints

- **Purpose:** page-local key list under a chart or at the page bottom.
- **Props:** `hints: {key: string, text: string, command: string}[]`.
- **Rendering:** row on `bg.titleBar`, 12px, keys bold `text.label`. Each hint is a `<button>` that dispatches `command`.

### StatusBar and Breadcrumb

- **Purpose:** bottom line: global key hints, the page's hint text, and the breadcrumb.
- **Rendering:** `border.divider` top, 11px, `text.muted`. Fixed text: `Enter runs · Esc clears, Esc again goes back · BACK goes back · a number opens that tab`. Then the page's registry hints. Then the breadcrumb in `text.label`: the last five history entries plus current, separated by ` › ` (`PORT › AAPL VAL › AAPL SURF 3.2`). Each crumb is a link that navigates to that entry (pushing a new entry, not truncating history).
- **A11y:** `<footer>`; breadcrumb is `<nav aria-label="Recent pages">` with `aria-current` on the last.

### Toggle and Selector

- **Purpose:** SURF control row and similar.
- **Toggle props:** `label`, `on: boolean`, `command: string`. Renders `☑ Label` / `☐ Label` as a `<button aria-pressed>`; off in `text.secondary`, on in `text.value`.
- **Selector props:** `label`, `options: {value, label}[]`, `value`, `command: (value) => string`, `variant: "amber" | "plain"`. `amber` renders like the mockup's axis button (`bg.panelHeader`, black bold, `Moneyness ▾`) and opens a menu; `plain` renders radio text (`○ Listed Exp  ● Tenors`) as a `role="radiogroup"`.
- **Keyboard:** each has a page-local letter (e.g. `M`, `E`) listed in KeyHints, which dispatches the same command as a click.
- **State:** selections that change what is shown live in the URL query ([state-and-data.md](state-and-data.md#client-state)).

### FormField

- **Purpose:** TRD form, calculator inputs, WL add, settings.
- **Props:** `n: number` (for the `N) Label`), `label`, `name`, `type: "text" | "decimal" | "date" | "select"`, `value`, `onChange`, `error?: string`, `hint?: string` (e.g. FX source), `required`.
- **Rendering:** label above input, `text.label` 12px `N) Label`; input on `bg.input`, `border.input`, white. Decimal inputs keep the user's string; the browser parses nothing for maths, it sends strings.
- **Errors:** server validation messages under the field in `text.message`, linked with `aria-describedby`; focus moves to the first field with an error.
- **Keyboard:** typing `N` in the command line while on the page focuses field `N` (numbered rows rule). Tab order follows numbers. Enter in the last field submits only if the page says so (TRD: no; the `Book` button or `7` does).

### Chart wrappers

All in `app/web/src/charts/`, built on the library chosen in [charts.md](charts.md). Each takes API series as-is and a `state`; none derives values.

| Component | Props (beyond `state`, `ariaLabel`, `height`) | Used on |
|---|---|---|
| `LineChart` | `series: {name, points: [t, value][], style, colourToken}[]`, `xType: "time" \| "category"`, `yFormat` | FX, ECO, SURF term and IV vs HV, GP, WIRP path |
| `Curve` | `curves: {name, points: [tenorLabel, years, value][], style}[]`, sqrt-scaled tenor axis | RATES, SURF term |
| `Heatmap` | `rows`, `cols`, `cells: Val<string>[][]`, `ramp`, `legend` | SURF 3.1 Vol Table |
| `Surface3D` | `grid` (see [charts.md](charts.md#surf-3d-surface)), `quotes`, `atm`, `extrapolatedFromIndex`, `legend`, `axis`, `onHover` | SURF 3.2 |
| `Histogram` / `Density` | `bins` or `points`, `markers: {label, value}[]` | VAL belief band and density |
| `Sparkline` | `points`, `colourToken` | WL, VOLS, PORT (optional) |
| `CandleChart` | `bars: [t, o, h, l, c][]`, `overlays: LineSeries[]` | FX, GP |

States: `loading` (axes drawn, no series), `unavailable` (fill `bg.unavailable`, centred reason in `text.muted`), `empty` (axes plus `No data for this range`). Every chart has `role="img"` and an `aria-label` that names what it shows, plus a visually hidden table of the plotted points (the `Show data` ▾ menu item also reveals it), so the data is reachable without the chart.

### MapEmbed

- **Purpose:** GEO page.
- **Props:** `style` (MVT style URL from `/api/geo/style`), `layers: {id, label, visible}[]`, `onLayerToggle`, `state`.
- **Rendering:** MapLibre canvas filling the panel body; layer picker is a list of Toggles in a side panel. Attribution text required by the tiles is shown.
- **States:** `unavailable` shows `GIS unavailable: <reason>` (from `GeoUnavailable`) and no map.
- **A11y:** `role="region" aria-label="Map"`; the layer picker is keyboard operable; feature info appears in a panel table, not only in popups.

### Toast and Banner

- **Banner:** a full-width line at the top of the page body, `bg.base` with a 1px `border.divider` bottom, text in `text.muted` (informational) or `text.message` (problem). Not dismissible when it states a system condition. Used for `Notifications paused (development)` (when `NOTIFY_OUTBOUND_ENABLED=0`), `GIS unavailable`, `AI runner disabled`, `Read only: write token needed for changes` (tunnel without token).
- **Toast:** bottom-right, `z.toast`, black with `border.panel`, auto-dismiss 6 s, `role="status"`. Used for write confirmations (`Trade 1042 booked`) and failures (`Trade rejected: qty must be > 0`), and mirrored in the MessageArea.

### EmptyState and UnavailableState

- **EmptyState:** `text.muted` line inside the panel body with an optional command hint, e.g. `No trades yet · type TRD and fill the form`, `Watchlist is empty · type WL ADD <TICKER>`.
- **UnavailableState:** fills the panel body with `bg.unavailable`; first line `Unavailable` (`text.muted`, bold), second line the API's reason verbatim, third line `Source: <source> · Last good: <as_of>` when known. Variants: `warming_up` (first line `Warming up`), `not_free` (first line `Not available on free data`, used for options flow, real-time quotes, full historical chains, CME FedWatch), `non_us_filer` (first line `No SEC filings — manual input`).
