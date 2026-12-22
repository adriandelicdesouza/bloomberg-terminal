# Valuation UX (VAL page)

Status: design only. Implementation is not started in this branch.
Scope: the equity VAL page in `app/web/src/pages/security/val/ValPage.tsx`.
Spec it extends: `docs/spec/frontend/pages/SEC-VAL.md`.

## Inputs considered

Three UX proposals were drafted: (a) analyst workflow with sensitivity focus,
(b) Bloomberg-style dense keyboard terminal, (c) progressive disclosure.
Web research was thin. Koyfin's layout and an official OpenBB DCF page were not
found, and the Damodaran and Finbox points come from third-party blogs. The
design below rests on design judgment, not on verified competitor screens.

## Chosen design

1. **Progressive disclosure as the spine (c).** Summary first, then drill into
   assumptions, WACC and the trace.
2. **Range before point estimate.** The summary shows fair value with a
   sensitivity range (min to max across the WACC x terminal growth grid) and
   the price marker.
3. **Sensitivity grid as the main editing surface (a).** WACC x terminal growth,
   7 x 7 maximum, base cell outlined.
4. **Keyboard parity (b).** The existing row commands (`11`-`39`), `GP`, `DCF`
   and `2`/`3` stay. No new mnemonic language is added in this change.
5. **Every number carries source, as-of and state.** The browser shows the
   value, source and as-of from the API. A stale or unavailable value is shown
   with its badge, never as a plain number.

## Screens

- **Summary.** Fair value per share, range band, price, upside, verdict
  (Undervalued / Fair / Overvalued with % gap).
- **Assumptions.** Value, consensus or default, delta, source, as-of.
- **Sensitivity.** WACC x terminal growth grid, computed in Python.
- **WACC breakdown.** Cost of equity, after-tax cost of debt, weights, each
  input with source and date.
- **Trace.** FCF by year, discount factors, terminal value, equity-to-share
  bridge.
- **Comps and export.** Not built. Comps (#719) and export (#718) are not on
  `main`. A panel is built only after they merge.

## States

Loading, unavailable (API reason shown), warming_up (reason shown), stale
(value with badge), error (retry control). A missing value is never formatted.

## Rules

- All arithmetic is in Python. The browser only formats.
- Dark and light use the existing tokens in `app/web/src/theme/tokens`.
- No horizontal scroll at 1920x1080.
- No new dependencies outside O15 in `docs/spec/01-decisions.md`.
- Engine golden values are not changed.

## Open items

- Sensitivity endpoint: a `GET /api/val/{id}/sensitivity` that runs the engine
  per grid cell. Cost per request has not been measured.
- Comps panel and export: deferred until #718 and #719 are on `main`.
