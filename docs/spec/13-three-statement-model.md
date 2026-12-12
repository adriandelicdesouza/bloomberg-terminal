# 13 Three-statement model

**Status: proposed.** Adrian asked for one running three-statement model (income statement, balance sheet, cash flow) that the valuation inputs feed, on 2026-12-08. Its design is open; the points below are the proposal and its open questions. No decision number is added here.

## What exists today

| Piece | Where | What it does | Gap |
|---|---|---|---|
| Five-year driver forecast | `packages/engine/src/erp_engine/forecast.py` `project()`, `inputs.py` `YearDrivers` | Revenue from growth, EBIT from margin, D&A, capex, NWC and SBC as percentages. Outputs FCFF | No balance sheet, no interest, no tax on a P&L line, no cash roll |
| Roll-forward | `packages/engine/src/erp_engine/rollforward.py` | Rolls value from the balance-sheet date to the valuation date | Not a statement |
| Standardised statements | `fin.datasets` ([03-data-model.md](03-data-model.md)) | Stored statement datasets, with the D10/D11 first- and latest-reported rules | Not forecast |
| Filing facts | `source.reported_facts` | Every reported tag, with filing and period | Input to history |

So the engine projects only the cash-flow lines it needs. A three-statement model has to be added. It does not replace the engine.

## Boundary

- **`erp_engine` stays the only valuation path** ([D8](01-decisions.md#d8)). The three-statement model produces the forecast drivers and FCFF that the engine values. It adds no second DCF, and the oracle stays a test-only check.
- **Python does the arithmetic.** The model runs in Python with Decimal ([D8](01-decisions.md#d8), [04](04-engines-and-analytics.md)). The browser shows results only.
- **Free data only.** History comes from SEC filing facts and `fin.datasets`. No paid source.

## Proposed structure

1. **Income statement.** Revenue, cost lines, operating income, interest, tax, net income. Forecast from the drivers the input graphs set ([12-valuation-input-graphs.md](12-valuation-input-graphs.md)).
2. **Balance sheet.** Working capital, PP&E, intangibles, debt, leases, equity. Forecast from the same drivers and the cash roll.
3. **Cash flow.** Derived from the income statement and the balance-sheet changes. Its free cash flow to the firm is what `erp_engine` values.
4. **Link to the engine.** The model outputs `YearDrivers` and FCFF per year, with its opening balances. The engine's inputs keep their source and as-of.

## Integrity checks

These run in Python on every model run. The browser shows the result.

- The balance sheet balances in every forecast year.
- Cash on the balance sheet ties to the cash-flow statement.
- Every forecast line has a driver and a source. A line with no driver is shown as unavailable, not zero.
- Derived FCFF equals the cash-flow statement's FCFF definition.

## Data needed

| Data | Source | Note |
|---|---|---|
| Historical income statement and balance sheet lines | `fin.datasets`, `source.reported_facts` (SEC companyfacts) | US filers with XBRL. Non-US filers stay unavailable |
| Opening balances | Latest balance-sheet date in the filings | Vintage kept |
| Interest rates on debt | Filing facts; market rates from FRED where needed | Free |

## Latency

Targets, not measured. The model is a few hundred Decimal operations per year, so one run should fit inside the drag-preview budget in [12](12-valuation-input-graphs.md#compute-and-latency-budget). M1 benchmarks it.

## Decided 2026-12-08

Adrian's answers, in his words where it matters:

1. **Scope: full forecast (option a).** Every line in the income statement, balance sheet and cash flow gets a driver. The historicals are the starting point, and the forecast lines are draggable and editable as the input graphs describe ([12](12-valuation-input-graphs.md)).
2. **Filers: US only (option a).**
3. **Balance sheet: grouped (option a), about 15 lines.** Each group keeps the filing tags it came from.
4. **Replaces the existing projection.** The model replaces `erp_engine`'s driver projection (`forecast.py` `project()`), as an upgrade. The engine still values the FCFF. Where the model lives is still open (below).
5. (Peer set, input graphs) Option c: SIC by default, hand list overrides.
6. (Rerun on drag) Default: rerun on drag, debounced, with the automatic fall back to apply-on-click if the M1 benchmark is over 500 ms at p95.
7. (Filing fields) Option a: engine inputs first, then FA fields.
8. (Minimum history) Option a: 5 years for the self histogram, 10 for CAGR-10.

## Still open

- **Location of the model.** Replacing the projection does not say whether the model is a new package (`packages/statements`) or a module inside `packages/engine`. The engine is stdlib-only, so the recommendation remains a new package. Needs a yes.

## Tests required (for the build issues)

- Balance sheet balances in every forecast year for a golden set of filers.
- Cash ties out.
- A three-statement run that holds every line flat reproduces the existing driver forecast (no change in engine values).
- Engine golden values change only with a version bump ([08](08-testing-and-ci.md)).

## Implementation notes (2026-12-12, valuation hardening)

- The engine's opening balance sheet takes reported lines through `Opening.from_balance_sheet`. Unset lines fall back to `Opening.from_nwc`. Any residual gap is an explicit balancing plug on `other_noncurrent_assets` (claims surplus) or `other_liabilities` (assets surplus). It is never booked to cash, debt or the operating lines.
- The app passes debt, the cost of debt (risk-free plus spread), cash, PP&E and equity into `Operating`. Interest now reduces net income and cash. FCFF stays unlevered, and the engine's per-share value does not change with these lines (tested).
- Operating NWC keeps the NWC-ratio basis used by the forecast, so FCFF is unchanged.
