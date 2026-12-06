# Security tab 1: VAL (Valuation)

Opened by `<TICKER>`, `<TICKER> VAL` or `1`. The shell is in [SEC.md](SEC.md).

## Panels

Two equal columns (`grid-template-columns: repeat(2, minmax(0, 1fr))`), as in the mockup.

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `Fair Value - erp_engine FCFF Base Case ▾` | left | `Compare with run…` (pick a prior run), `Inputs with sources`, `Price graph` (GP), `What-if (DCF)` (only if [FQ9](../open-questions.md#fq9)(c) is approved) |
| 2 | `Belief Band · 10-90% ▾` | left, under 1 | `Show density`, `Show draws count` |
| 3 | `Audit and Signals ▾` | right | `Signal weights`, `Audit thresholds` |
| 4 | `AI Narrative (Draft) ▾` | right, under 3 | `Open in AI` (M6), `Model and time` |

The mockup has panels 1, 3 and 4. Panel 2 (the belief band) comes from [06](../../06-frontend.md#security-page-tab-1-val-valuation) ("the belief band as a horizontal band, with the price marked") and from OPM's density view, which is being replaced.

## Tables

**Fair Value.** Rows 11–29.

| Label | API field | Format | Align | Colour |
|---|---|---|---|---|
| Field | `rows[].label` (`Fair Value / Shr`, `Price`, `Upside`, `WACC`, `Terminal Growth`, `Rev Growth Y1-5`, `EBIT Margin`, `Terminal % of EV`, `80% Belief Band`) | text | left | label |
| Prior Run | `rows[].prior` | per `rows[].format` | right | — |
| Curr | `rows[].current` | per `rows[].format` | right | — |
| Change | `rows[].change` | signed (`pctChg` for values, `pts` for rates) | right | sign |

- The API returns every value and every change. The browser computes no differences.
- Every row's tooltip gives the input's source and as-of, for example `WACC: rf UST10 FRED 12/05, ERP Damodaran 2026-01, beta 1.12 (5Y monthly)`.
- **Inputs with sources** in the ▾ menu opens a popover table: Input | Value | Source | As of.

**Audit and Signals.** Rows 21–29 for the audit, then 31–39 for signals.

The mockup numbers the audit 21–26 next to the fair value table's 11–19. Because they sit in different columns, the ranges don't collide, so fair value uses 11–19 and audit 21–29.

| Label | API field | Format | Align | Colour |
|---|---|---|---|---|
| Check | `label` (`erp_engine`, `Geometry median`, `dcf_core`, `Prior run`, then `Signal: DCF gap`, `Signal: Momentum`, `Signal: Relative`, `Signal: Analyst`, `Signal: Reversion`, `Verdict`) | text | left | label |
| Value | `value` | `price` or as given | right | — |
| Δ vs erp | `delta_vs_engine` | `pctChg`; engine row `—` | right | — |
| Status | `status` (`AUTH`, `PASS`, `WARN`, `FAIL`, `LONG`, `SHORT`, `NEUTRAL`) | text | right | flag: PASS and LONG up, FAIL and SHORT down, WARN warning, others plain |

`erp_engine` is always `AUTH` (authoritative, [D8](../../01-decisions.md)). The table follows the audit reframe in [#64](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/64).

## Charts

**Belief Band.** A horizontal band chart (the Density wrapper): x is value per share, with the 10–90% band shaded, a white price marker labelled `Price 231.40`, and an amber fair-value marker. `Show density` overlays the density curve from the API. Under the chart, a one-line readout: `P10 205.00 · P50 238.70 · P90 276.00 · draws 4,000 · run 12/06 01:30`.

## AI Narrative (Draft)

- Text from the latest narrative draft for this name, in `text.value`. The header always says `(Draft)` until the draft is approved, and then `(Approved <date>)`.
- Below the text: `Model <model> · <time> · drafts explain numbers and never produce them` in `text.muted`.
- **States:**
  - Runner disabled: `AI runner disabled (AI_RUNNER_ENABLED=0)` in `text.muted`.
  - No draft: `No narrative yet`.
  - The post-check found unmatched figures: a `CHECK` badge in `text.warning`, with the tooltip `Figures in this draft do not match tool results`.

## Keys

No page-local keys. Hints: `2 options · 3 vol surface · GP price graph · 11-39 open a row`.

## API

```text
GET /api/val/{id}/latest   -> {rows: ValRow[], run_id, prior_run_id, engine_version, as_of}
GET /api/val/{id}/belief   -> {p10, p50, p90, price, fair_value, density?: [x, y][], draws, run_at} (each a Val)
GET /api/val/{id}/audit    -> {rows: AuditRow[], as_of}
GET /api/val/{id}/signals  -> {families: SignalRow[], verdict: SignalRow, as_of}
GET /api/ai/drafts?subject={id}&kind=narrative&latest=1 -> Draft | null      (M6; until then 404 → "No narrative yet")
```

These are proposed for [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112), which needs the val routes added. Audit rows come from [#64](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/64), signals from [#63](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/63), and the belief run from [#60](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/60).

```ts
ValRow   { key; label; format: "price"|"pct"|"pctChg"|"range"; prior: Val; current: Val; change: Val; source: string; as_of: string }
AuditRow { key; label; value: Val; delta_vs_engine: Val|null; status: string; reason?: string }
SignalRow{ family; label; value: Val; status: string; detail?: Record<string,string> }
```

## States

- **Refresh:** 10 min stale time, because the nightly job rewrites these values. A ▾ item `Revalue now` (write, M4) is out of scope for M3.
- **No engine run yet:** the Fair Value panel shows `Unavailable · No valuation run for AAPL yet · next nightly run 01:30`.
- **Non-US filer:** Fair Value shows the `non_us_filer` UnavailableState.
- **Belief run missing:** `No belief run stored`.

## Replaces

- The Valuation tab's signals, engine and classic DCF views (`engine.js`, `signals_ui.js`, `/api/engine/jobs`, `/api/signals`, `/api/dcf/{ticker}`).
- OPM's `/combined` belief and density view.
- The classic DCF assumption editor is placed under FQ9(c).

## Wireframe

```text
<shell: AAPL US Equity · Valuation · tabs, 1) active>
┌Fair Value - erp_engine FCFF Base Case ▾───────────┐ ┌Audit and Signals ▾───────────────────────────────┐
│Field               Prior Run      Curr   Change   │ │Check               Value   Δ vs erp   Status     │
│11) Fair Value/Shr     236.10    240.65   +1.93%   │ │21) erp_engine      240.65        —    AUTH       │
│12) Price              229.56    231.40   +0.80%   │ │22) Geometry median 238.70   -0.81%    PASS       │
│13) Upside             +2.85%    +4.00%   +1.15    │ │23) dcf_core        230.80   -4.09%    PASS       │
│14) WACC                8.45%     8.40%   -0.05    │ │31) Signal: DCF gap  +4.0%             LONG       │
│...                                                │ │35) Verdict                            NEUTRAL    │
└───────────────────────────────────────────────────┘ └──────────────────────────────────────────────────┘
┌Belief Band · 10-90% ▾─────────────────────────────┐ ┌AI Narrative (Draft) ▾────────────────────────────┐
│      ░░░░░░░░░░░░░▓▓▓▓▓▓▓▓▓▓░░░░░░░░░░             │ │AI runner disabled (AI_RUNNER_ENABLED=0)          │
│   205        │231.40   ◆240.65          276       │ │                                                  │
│P10 205.00 · P50 238.70 · P90 276.00 · draws 4,000 │ └──────────────────────────────────────────────────┘
└───────────────────────────────────────────────────┘
```
