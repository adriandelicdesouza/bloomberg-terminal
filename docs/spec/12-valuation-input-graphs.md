# 12 Valuation input graphs

**Status: proposed.** Nothing here is approved. Items marked **Decision needed** wait for Adrian. This page adds no decision number and changes no approved decision. Where the idea conflicts with an approved decision, the conflict is named in [Conflicts with approved decisions](#conflicts-with-approved-decisions).

Source: Adrian's idea, 2026-12-08, and his answers in the project chat the same day.

## Context

The VAL page ([pages/SEC-VAL.md](frontend/pages/SEC-VAL.md)) shows one fair value from the nightly `erp_engine` run. The engine's inputs are shown in the "Inputs with sources" popover only as a table. Adrian wants each input to be inspectable and adjustable as a graph, with its history, a growth rate, and where it sits against its own past and against peers.

The starting point already in the repo:

| Existing piece | Where | What it gives this feature |
|---|---|---|
| VAL page: Fair Value table, Belief Band, Audit, Signals, `Inputs with sources` popover | [pages/SEC-VAL.md](frontend/pages/SEC-VAL.md), issue [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112) | The page the graphs sit on. Adds an "Inputs" panel or sub-tab |
| What-if DCF: defaults `GET /api/val/{id}/whatif/defaults` and open `POST /api/val/{id}/whatif` | `app/api/routers/val.py` (lines 454 and 503), [pages/SEC-DCF.md](frontend/pages/SEC-DCF.md), [D50(c)](01-decisions.md#d50) | An engine call with user inputs and nothing stored. The drag preview reuses this pattern |
| Engine forecast `project()` and `YearDrivers` | `packages/engine/src/erp_engine/forecast.py`, `inputs.py` | The five-year forecast the drag points set. The engine stays the only valuation path ([D8](01-decisions.md#d8)) |
| Belief draws with tracing off | [D33](01-decisions.md#d33) | Evidence that the Decimal engine can be called many times per request. Its speed is the open question below |
| Filing facts and frames | [03-data-model.md](03-data-model.md) (`source.reported_facts`, `fin.datasets`), `packages/data` `FilingsSource.frames` | The history for every filing field, and the cross-company data for peer histograms |
| `val.runs` with per-input source and timestamp | [03-data-model.md](03-data-model.md#val-and-sig-valuations-and-signals) | Each adjusted input can keep its source and as-of |

## Scope

### What the feature does

1. **Every model input is a graph.** Each engine input and each filing field that feeds the model has its own graph. Historical values are a line chart (for example annual revenue).
2. **Forecast from CAGR.** The forecast for a metric is a CAGR applied to its last actual value. Three windows are computed and shown together: **3, 5 and 10 years**. The default is **5 years**, and the user can change it.
3. **Hover window.** Hovering a forecast point opens a window with a histogram of that metric over the company's whole history, and a second histogram of the same metric across peers. The window marks where the point sits, as a percentile.
4. **Drag to reshape.** Dragging a forecast point changes that year's value. The five-year forecast is reshaped from the dragged points, and the placement is read against the histograms.
5. **Adjusted inputs.** A user's adjusted input overwrites the default for that run and feeds the three-statement model (see the open question on which model).
6. **Named scenarios.** A set of adjusted inputs can be saved under a name and recalled. **Decided 2026-12-08:** VAL graphs only (see open question 1).
7. **Rerun on drag.** Dragging reruns the valuation. If that is too slow, the fallback is apply-on-click: the point moves, and a button `Apply` reruns once.

### Out of scope

- Any valuation arithmetic in the browser. CAGR, percentiles, histogram bins, forecast values and fair value all come from the API ([charts.md](frontend/charts.md#interaction-rules)).
- AI-set inputs. The AI drafts only ([D22](01-decisions.md#d22)); it never sets an adjusted input.
- Broker execution, or any holding or order change from an input change.
- A second DCF. Every value comes from `erp_engine` ([D8](01-decisions.md#d8)).
- Non-US filers beyond the existing `non_us_filer` unavailable state.

## Data needed

Each value in a graph carries `source`, `as_of`, and for filings `accession` and `period`. A point with no value shows as unavailable, not as zero or an interpolation.

| Data | Use | Source (free) | Notes |
|---|---|---|---|
| Company history per filing field | Line chart; CAGR base; self histogram | SEC EDGAR companyfacts (`source.reported_facts`) | Same source as `FA`. Only US filers with XBRL. Stored per accession, so vintage is kept |
| Engine input history (margins, tax, capex, working capital, D&A, shares) | Same as above, for each engine input | Derived from the same facts through `fin.datasets` (ERP D10/D11 rules) | Derived values keep the tags they came from |
| Market inputs (WACC parts, risk-free rate, ERP, beta) | Shown as graphs over time, not forecast | FRED (rates), Damodaran ERP, price history from yfinance | Already in the engine's inputs with source |
| Peer metric history | Peer histogram in the hover window | SEC `frames` endpoint, one tag and period across all filers, then the peer set | `frames` is one request per tag and period, so a peer set does not need one request per company |
| Peer set membership | Which companies the histogram compares with | Not yet defined. Candidate: SIC code from SEC submissions (free, coarse) | Decided 2026-12-08: SIC by default, hand list overrides (open question 2) |

Limits, from [data-sources.md](data-sources.md): SEC needs a User-Agent contact from the environment, never in code, and the request rate must stay under SEC's fair-access limit. This feature adds no paid source.

Storage: the nightly job builds each graph's series, CAGR windows and histogram bins, and writes them to a new `val.input_series` table keyed by instrument, input key, as-of and run id. The table holds each point's value (NUMERIC), source and vintage. It is written by the job, not by a request.

## API routes (proposed)

All routes are read-only except `scenarios` writes and `apply`. Every response uses the `Val` shape with `source` and `as_of`.

```text
GET  /api/val/{id}/inputs                       -> {inputs: {key, label, unit, group, default: Val, source, as_of}[], as_of}
GET  /api/val/{id}/inputs/{key}/history         -> {points: [year, Val][], source, vintage}
GET  /api/val/{id}/inputs/{key}/cagr?windows=3,5,10&default=5
                                                -> {windows: {years, cagr: Val, base_year, base: Val}[], default_years}
GET  /api/val/{id}/inputs/{key}/distribution?scope=self|peers
                                                -> {bins: [lo, hi, count][], n, percentiles: {year, pct}[], scope_note}
POST /api/val/{id}/forecast/preview             body {years: number, overrides: {key: {year: decimal string}}}
                                                -> {fair_value: Val, delta_pct: Val, rows: {year, value: Val}[], as_of}
                                                   Nothing stored. Same engine call as the what-if route
POST /api/val/{id}/inputs/apply                 body {overrides: {...}, scenario_id?: string}
                                                -> {run_id, fair_value: Val, engine_version}
                                                   Writes a val.runs row, trigger "manual", with overrides and their source
GET  /api/val/{id}/scenarios                    -> {scenarios: {id, name, overrides_count, updated_at}[]}
POST /api/val/{id}/scenarios                    body {name, overrides}     (Decision needed, see conflicts)
PUT  /api/val/{id}/scenarios/{sid}              body {name?, overrides?}
DELETE /api/val/{id}/scenarios/{sid}
```

Notes:

- Decimal values go over the wire as decimal strings. The browser formats them and never parses them as financial numbers (the same rule as [SEC-DCF.md](frontend/pages/SEC-DCF.md)).
- `forecast/preview` is an open POST with a body, like the what-if route, so it sends no secret and reads nothing from the browser.
- `inputs/apply` is a write. It is only for a user action, through the same write token as trades ([SET.md](frontend/pages/SET.md)).
- Routes are proposed for an M3/M4 issue. Filed as sub-issues of [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112) once this spec is accepted.

## Compute and latency budget

These are targets. They are not measured. M1 benchmarks the engine per call (see [O12](01-decisions.md#o12) and [D33](01-decisions.md#d33)), and the numbers below get checked then.

| Operation | Where | Target (p95) | If missed |
|---|---|---|---|
| Read a graph's history, CAGR or histogram | Stored series, nightly job | 200 ms | Check the index on `val.input_series` |
| Hover window open | Stored distribution | 150 ms | Prefetch on the page's first load |
| Drag preview (one forecast recompute and fair value) | Engine, one call, trace off | 300 ms server time, plus network | Apply-on-click (fallback below) |
| Apply (writes a run) | Engine plus one `val.runs` row | 1 s | Show a spinner; no budget change needed |
| Nightly build of series and histograms per name | Job | Fits the nightly window with the existing valuation runs | Build histograms only for names in the watchlist first |

Drag behaviour:

- Drag events are debounced at 150 ms. At most one preview is in flight per page; a new drag cancels the one before it.
- **Fallback (apply-on-click)**: when the M1 benchmark shows the drag preview above 500 ms at p95 on the homeserver, dragging moves the point only, and `Apply` runs the preview. The page then shows `Preview not run: Apply to rerun` in `text.muted`. This is the only thing that changes; the API stays the same.

Peer histogram: the peer set is capped (proposed 50 names), so one `frames` pull per tag and period covers the set. It is built in the nightly job, not on request.

## Must-have versus later

**Must-have (first build)**

- Line chart of history for each engine input, with source and as-of in the tooltip.
- CAGR for 3, 5 and 10 years, all shown, default 5, changeable. Computed by the API.
- Drag a forecast point and see the fair value rerun (or apply-on-click if the benchmark fails).
- Hover window with the self histogram and the point's percentile.
- Adjusted inputs stored with each run, with source. The run feeds the valuation.

**Later**

- Peer histograms (needs the peer set decision and the `frames` build).
- Named scenarios (needs the decision on storage).
- A graph for every filing field, not only the engine inputs. This is in Adrian's ask, so it is **planned**, but it is large. Proposed order: engine inputs first, then the `FA` fields.
- Three-statement linkage (needs the decision on which model).

## Conflicts with approved decisions

1. **Named scenarios versus [D50(c)](01-decisions.md#d50), resolved 2026-12-08 in favour of the VAL-only option.** D50 says the classic DCF what-if "stores nothing: no draft, no saved scenario, no localStorage". Adrian's answer, "Named scenarios: yes", asks for the opposite. This spec does not reopen D50. It needs a new decision that either (a) keeps `<TICKER> DCF` unsaved and stores scenarios only on the VAL input graphs, or (b) changes D50(c). **Decision needed.**
2. **Three-statement model, required as of 2026-12-08.** The idea says adjusted inputs "feed the three-statement model". The spec does not define a three-statement model. `erp_engine` projects FCFF from `YearDrivers` (`forecast.py`), and `fin.datasets` holds standardised statements. A full IS/BS/CF model is not in [04](04-engines-and-analytics.md) or [03](03-data-model.md). **Decided 2026-12-08:** required; see open question 3.

## Open questions for Adrian

1. **Scenarios storage. Decided 2026-12-08: option (a).** Named scenarios are stored for the VAL input graphs only. The DCF what-if page stays unsaved, as D50(c) says. D50 is unchanged.
2. **Peer set. Decided 2026-12-08: option (c), SIC by default with a hand list that overrides it.** Which companies are peers? Options: SIC code from SEC submissions (free, coarse); a sector list Adrian keeps by hand; or both, with the hand list overriding. Recommended and decided: SIC first, hand list overrides. A histogram with fewer than 5 peers shows `Too few peers` instead of a bar chart.
3. **Three-statement model. Decided 2026-12-08: required.** Adrian asked for one running three-statement model (income statement, balance sheet, cash flow) that adjusted inputs feed. It is a separate build from the input graphs and needs its own spec section before its issues are filed. The earlier answer of "the existing FCFF projection" was withdrawn the same day, so the first build is not FCFF-only.
4. **Rerun on drag. Decided 2026-12-08: default is rerun, with automatic fall back.** Keep the fallback as the default, and rerun on drag only after the benchmark passes? Recommended: yes, default to rerun on drag, with the fallback set by the benchmark.
5. **Filing fields. Decided 2026-12-08: option (a), engine inputs first.** Are all filing fields needed in the first build, or the engine inputs first? Recommended: engine inputs first.
6. **Minimum history. Decided 2026-12-08: option (a).** How many years of history must a company have for a histogram? Recommended: 5 years for a self histogram and 10 for CAGR-10. A shorter history shows `Not enough history for 10Y CAGR`.

## Three-statement model: open design points

Before its issues are filed, the three-statement model needs answers to:

- **Engine boundary.** The model produces FCFF, and `erp_engine` still values it ([D8](01-decisions.md#d8)). The model adds no second DCF.
- **Source of history.** Opening balances and historical statements come from `fin.datasets` and the stored filing facts, with source and vintage kept.
- **Integrity checks.** Balance sheet balances, cash ties out, and every forecast line keeps its driver. The checks are in Python, and the browser shows results only.
- **Scope of the first build.** Which lines are forecast, and which are held flat, for US filers.

## Tests required (for the build issues)

- Engine: a CAGR-based forecast with an overridden year equals a direct engine run on the same inputs (golden check; engine version bump if the golden values change, per [08](08-testing-and-ci.md)).
- API: every graph returns `source` and `as_of`; a missing point is `unavailable`, never 0.
- Browser: no CAGR, percentile, bin or fair-value arithmetic. A lint or unit test that forbids these in the chart code.
- Latency: the drag preview p95 is measured on the homeserver; the result decides rerun versus fallback.

## Definition of done (this spec)

- The open questions above are answered, or the spec says what it does while they are open.
- The decisions named in conflicts are recorded as decisions before the build issues are filed.
