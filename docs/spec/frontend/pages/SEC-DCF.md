# Security code DCF (classic what-if)

Opened by `<TICKER> DCF`, or by typing `DCF` on a security. It is a security code, not a numbered tab (FQ9(c), approved by the owner). The shell is in [SEC.md](SEC.md).

## Purpose

The old UI's classic DCF page let the user change the engine's assumptions and see the result. #62 rebuilds the valuation on `erp_engine`. This page keeps the what-if form on top of that engine.

**The browser computes no valuation numbers.** Every WACC preview, fair value and year-by-year row comes from the API calculator, through an open POST. **Nothing is stored unless you save a scenario.** Inputs are not kept in localStorage or as drafts; leaving the page discards unsaved inputs. A saved scenario is a named, versioned record of inputs, result and engine version (`val.scenarios`, `val.scenario_versions`), appended to and never edited. Saving is refused when the run has no fair value. Each what-if driver (growth, EBIT margin, D&A, capex) is charted against its yearly ratio from the stored filings. Driver charts show history only; the engine still takes the aggregate driver values, so per-year line-item paths need an engine change (version bump).

## Panels

| # | Panel header | Column | Content |
|---|---|---|---|
| 1 | `DCF What-if · engine inputs` | left | Editable form. One decimal field per input, numbered 1), 2)…, each with its unit text. Buttons `Preview WACC` and `Run what-if`. |
| 2 | `Result` | right | WACC, fair value per share, enterprise value (USD m). Empty until a run. |
| 3 | `Year by year` | right, under 2 | Year, FCF, PV from the calculator. |

## Inputs

- The form starts from `GET /api/val/{id}/whatif/defaults`, which holds the engine's current inputs (decimal strings).
- A field accepts a decimal string only. The browser checks the shape (`0.085`, `-1.5`) and never parses or scales it. An invalid field shows `Enter a decimal number, for example 0.085` and disables both buttons.
- Units: `pct` as a decimal fraction (`0.085` = 8.5%), `x` a multiple, `usd` and `m` in USD (millions for `m`), `year` a year.

## Actions

- `Preview WACC`: `POST /api/val/{id}/whatif` with `{"mode": "wacc", "inputs": {...}}`. Shows the WACC only.
- `Run what-if`: the same POST with `"mode": "full"`. Shows the result and the year-by-year table.
- Both calls go through `apiFetch`, so each carries an `Idempotency-Key`. A refusal shows `Calculator refused the inputs (HTTP n)`, with the status.

## Keys

None. Hints: none.

## API

```text
GET  /api/val/{id}/whatif/defaults -> {inputs: {key, label, value, unit}[], as_of}
POST /api/val/{id}/whatif          -> {wacc: Val, fair_value: Val, enterprise_value: Val, rows: {year, fcf: Val, pv: Val}[], as_of}
```

These are proposed for [#62](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/62) (the engine-backed calculator). The response types live in `app/web/src/pages/security/types.ts` until they are generated.

## States

- **Loading:** the form shows `Loading…` until the defaults arrive.
- **Unavailable or warming up:** the form shows the API reason. Results are not shown.
- **Before a run:** `No result yet` in the year table, and `Run the what-if to see a result` in the result panel.
- **Calculator error:** the result panel shows the API status or reason.

## Replaces

The classic DCF page of the old UI (`frontend/`, retired in #135).
