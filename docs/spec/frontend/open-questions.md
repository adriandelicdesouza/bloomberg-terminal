# Frontend open questions

The frontend choices this spec could not settle from the approved docs. Each has a recommended answer. **Blocking** questions hold their issues at `needs-decision`. **Non-blocking** ones use the recommended default until Adrian says otherwise, so their issues stay `agent-ready`.

**Status (2026-12-07):** FQ1 to FQ7 are decided as recommended, recorded in [D47](../01-decisions.md#d47). FQ8 is decided as [D35](../01-decisions.md#d35). FQ9 is decided as recommended, recorded in [D50](../01-decisions.md#d50). FQ10 is decided in [D42](../01-decisions.md#d42).

When Adrian answers, record the answer in [01-decisions.md](../01-decisions.md) with a new D-number, update the file this question links to, and relabel the listed issues.

<a id="fq1"></a>
**FQ1. Router and data grid ([O17](../01-decisions.md#o17)).** Non-blocking.
- **Recommended:** approve O17 as proposed: no router library (registry plus a URL-sync hook) and no data-grid library (plain tables).
- Affects: [state-and-data.md](state-and-data.md#library-choices), #117.

<a id="fq2"></a>
**FQ2. Chart library ([O3](../01-decisions.md#o3)).** Non-blocking.
- **Recommended:** Apache ECharts plus echarts-gl, loaded lazily (echarts-gl only on SURF 3.2).
- Affects: [charts.md](charts.md#library), the chart theme issue, #116.

<a id="fq3"></a>
**FQ3. Font.** Non-blocking.
- The mockup loads Roboto Mono from Google Fonts. Loading from Google means an outside request on every visit and a CSP exception.
- **Recommended:** self-host Roboto Mono (Apache 2.0) as woff2 files committed under `app/web/public/fonts/` (400, 500 and 700 weights, Latin subset). This needs no npm dependency, and the system monospace stack is the fallback.
- Affects: [tokens.md](tokens.md#type), #116.

<a id="fq4"></a>
**FQ4. Minimum supported width.** Non-blocking.
- **Recommended:** 1280 px is the supported desktop minimum, designed at 1440×900. Below about 960 px the panels stack in one column. Phone layouts are not designed.
- Affects: [tokens.md](tokens.md#layout), the e2e min-width spec.

<a id="fq5"></a>
**FQ5. Frontend test and dev dependencies (extends [O15](../01-decisions.md#o15)).** **Decided: approved as recommended (owner, 2026-12-10).** The packages below are dev-only and ship nothing in the production bundle. Unblocks #211, #212 and #213.
- **Recommended:** approve these dev-only packages. None of them ships in the production bundle.
  - `@playwright/test`: end-to-end tests and visual regression.
  - `@axe-core/playwright`: accessibility checks.
  - `@ladle/react`: component catalogue.
  - `jsdom` and `@testing-library/react`: interactive component tests in vitest.
  - `@typescript-eslint/*` and `eslint-plugin-react-hooks`: lint config, if #115 needs them beyond `eslint`.
- Without these, the harness, axe, catalogue and visual-regression issues cannot start, and page issues fall back to static render tests only.
- Blocks: #211 (catalogue), #212 (Playwright and visual regression) and #213 (axe).

<a id="fq6"></a>
**FQ6. Large tables.** Non-blocking.
- **Recommended:** no virtualisation library. A table shows the first 500 rows, with `MORE` to append another 500. Only ECO observations, NEWS and long trade histories are expected to exceed 500 rows.
- The alternative is `@tanstack/react-virtual`, a new dependency.
- Affects: [components.md](components.md#datatable).

<a id="fq7"></a>
**FQ7. `95) Export` and `96) Settings`.** Non-blocking.
- The mockup shows both actions but does not define them.
- **Recommended:**
  - `95` downloads the current page's exportable tables as CSV. The values are the API's decimal strings, unformatted, with a `source` and `as_of` column. The old signals page had a CSV download.
  - `96` and the new code `SET` open a Settings page with three items: the write token (stored in this browser; shown only as set or not set), the display time zone (America/Toronto, read only for now), and the build and API version.
- Affects: [commands.md](commands.md#code-table), the shell issue (#117) and the title-bar issue (#118).

<a id="fq8"></a>
**FQ8. SURF sub-tab numbering ([O6](../01-decisions.md#o6)).** **Decided: [D35](../01-decisions.md#d35)** (the eight below).
- **Recommended:** the seed's eight sub-tabs: `3.1` Vol Table, `3.2` 3D Surface, `3.3` Smile, `3.4` Term, `3.5` Skew, `3.6` Forwards, `3.7` Dividends, `3.8` Prices.
- Blocks: #125, #219, #220 and #221. #222 (the bottom row) does not depend on numbering, but it waits on #125.

<a id="fq9"></a>
**FQ9. Old-UI features the spec does not place.** **Decided: [D50](../01-decisions.md#d50)** (the recommended option for each of (a), (b) and (c)).
- The vanilla terminal has these, and no M3 page covers them:
  - **(a) Market overview (`MKT`).** Indices, movers and the ticker strip from `/api/market/overview`. **Recommended:** a new global code `MKT` (M3), with an indices table, movers and a sector table.
  - **(b) Portfolio extras.** STATS (weights, risk share), history (NAV chart), checks and the group pie. **Recommended:** PORT function tabs `1) Holdings`, `2) Stats`, `3) History` and `4) Checks`. The group pie becomes a table, because the spec avoids pie charts.
  - **(c) Classic DCF what-if.** Editable assumptions with WACC preview (#62 rebuilds this on erp_engine). **Recommended:** a security code `DCF` (not a numbered tab). It shows the engine's inputs as an editable form, and every result comes from the API calculator (an open POST). Nothing is stored.
- Already placed elsewhere, no question:
  - news search → NEWS (M5);
  - price alerts → ALRT (M5);
  - stock detail metrics → DES and FA;
  - the price-history chart → GP;
  - macro cards → ECO;
  - the engine distribution → the VAL belief panel;
  - the options lab → OPT and SURF;
  - OPM's implied-price density → the VAL belief panel;
  - forex bars and periods → FX controls.
- Dropped by [D11](../01-decisions.md#d11) and [O8](../01-decisions.md#o8): forex paper trading, replay and backtest.
- Blocks: #225 (MKT), #226 (PORT tabs) and #227 (DCF).

<a id="fq10"></a>
**FQ10. DES locations ([O5](../01-decisions.md#o5)).** **Decided: [D42](../01-decisions.md#d42)** (headquarters plus manual locations).
- **Recommended:** DES shows the SEC headquarters address now. Manual extra locations come later, once O5 is decided, and the Locations panel says `Headquarters only (more locations need O5)`.
- Affects: [pages/SEC-DES.md](pages/SEC-DES.md).
