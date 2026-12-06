# Frontend tests

Extends [08-testing-and-ci.md](../08-testing-and-ci.md) (the `web` job). Everything here runs in CI on every PR that touches `app/web/**`, `scripts/gen_api_types.py` or the API schema.

Test dependencies beyond [O15](../01-decisions.md#o15) need approval: see [FQ5](open-questions.md#fq5). Until FQ5 is answered, the parts marked **(FQ5)** below are specified but not built.

## Layout

```text
app/web/
  src/**/*.test.ts(x)        # vitest unit and component tests, next to the code
  src/fixtures/**            # SAMPLE DATA fixtures, typed from schema.gen.ts
  catalogue/**               # component catalogue stories (FQ5)
  e2e/**                     # Playwright specs (FQ5)
  e2e/__screenshots__/**     # visual baselines, committed
```

## Unit tests (vitest)

| Area | What is tested |
|---|---|
| `codes/` | Every grammar production and every resolution rule in [commands.md](commands.md#resolution-order), table-driven: input line + context → `Command`. Collision cases (`FX US`, `C` on SURF vs `C US VAL`), reserved numbers 94–96, planned codes, every message in the [message table](commands.md#messages) word for word |
| `codes/registry` | No duplicate codes, aliases or page keys; every `live` code has a page; HELP order |
| `shell/history` | push, replace on toggle, back at idx 0, popstate pointer moves, deep-link start, 50-entry cap, breadcrumb of last five |
| `format/` | Each formatter in [state-and-data.md](state-and-data.md#number-and-date-formatting), table-driven, including rounding half-even on strings, negatives, zero, thousands separators and America/Toronto across DST |
| `api/val` | `display()` for every status; `compareDecimal` ordering |
| `theme/` | Token contrast test (below); TS and CSS tokens identical |
| `charts/theme` | Theme maps only token values (no raw hex outside tokens) |

Component tests render with `react-dom/server` `renderToStaticMarkup` (no DOM library) for static states. Interactive tests need a DOM: `jsdom` and `@testing-library/react` **(FQ5)**. Until FQ5 is answered, interaction is covered by Playwright instead, and pure logic is kept out of components so vitest can test it.

## Token contrast test

`app/web/src/theme/contrast.test.ts`:

- Computes the WCAG relative-luminance ratio for every **allowed** pair in [tokens.md § Contrast table](tokens.md#contrast-table) and asserts ≥ 4.5:1.
- Asserts that the **forbidden** pairs are not used: each component's style map (`design/**/styles.ts`) declares its `{text, background}` token pairs, and the test checks them against the allowed list.
- Fails if a token value changes without the table in tokens.md being updated (the test reads its expected pairs from a JSON generated from the table: `app/web/src/theme/contrast-pairs.json`).

## Component catalogue

**Recommendation: Ladle** (`@ladle/react`) **(FQ5)**. It is Vite-native, small, and uses the same story format as Storybook, so a later switch is cheap. Storybook is heavier and brings its own builder.

- One story file per component in [components.md](components.md), one story per state (default, loading, unavailable, warming_up, stale, error, empty, focus where visual).
- Every fixture is visibly labelled: stories render inside a frame whose header reads `SAMPLE DATA`.
- `npm run catalogue` serves it locally; CI builds it (`ladle build`) to catch broken stories. It is never served by the API.
- If FQ5 rejects Ladle, the fallback is a dev-only `CAT` page inside the app (excluded from production builds by `import.meta.env.DEV`), with the same stories.

## End-to-end (Playwright) **(FQ5)**

`@playwright/test` against `vite preview` with the API mocked by route interception from the same fixtures (no backend in CI). Chromium only. Viewport 1440×900, plus 1280×800 for the minimum-width check.

Required specs:

| Spec | Asserts |
|---|---|
| `codes.keyboard.spec.ts` | Every `live` code in the registry opens by typing it + Enter: title-bar function block text, URL and breadcrumb match |
| `codes.mouse.spec.ts` | Every HELP row, function tab, sub-tab, numbered-row link, toggle and KeyHint opens the same route/state as typing its command (compares URL and `data-cmd`) |
| `history.spec.ts` | Back via `BACK`, `94`, Esc on empty line and the `◀ 94) Back` button; browser back and forward; reload restores page and query toggles; deep link to `/AAPL/SURF/3.2?axis=delta` |
| `esc.spec.ts` | Esc clears a non-empty line without navigating; Esc on empty line goes back; Esc at idx 0 shows `Nothing to go back to` |
| `numbers.spec.ts` | Tabs `1`–`6`, sub-tabs `3.1`–`3.8`, rows `NN`, invalid numbers give the exact messages |
| `states.spec.ts` | Each page with every query returning `unavailable`, `warming_up`, `stale` and a 500: correct state text, no fabricated values |
| `write.spec.ts` | TRD booking: 401 shows the read-only message and keeps the form; with token, success toast and invalidated holdings; double click books once (one request with the idempotency key) |
| `minwidth.spec.ts` | At 1280 px no horizontal page scroll; at 900 px panels stack, nothing overlaps (bounding-box checks) |

Each page issue adds its own spec file `e2e/pages/<code>.spec.ts` with its keyboard path, mouse path and states.

CI runs Playwright with `--trace off` (traces are large and may capture fixture data in artifacts); locally `--trace on-first-retry` is allowed.

## Visual regression **(FQ5)**

- Playwright `toHaveScreenshot()` per page and per tab/sub-tab against fixtures, at 1440×900, fonts self-hosted so rendering is stable, animations off.
- Threshold `maxDiffPixelRatio: 0.002`.
- Baselines committed under `e2e/__screenshots__/`, generated in the CI container image (Linux Chromium) so local OS differences do not cause churn; `npm run e2e:update` regenerates them inside the same image.
- A baseline change must be explained in the PR body.

## Accessibility (axe) **(FQ5)**

- `@axe-core/playwright` runs on every page and tab in the e2e suite, rules WCAG 2.1 A and AA.
- Zero violations allowed. `color-contrast` is enabled (it double-checks the token test on real renders).
- Extra assertions: one `<h1>` (the function block); every table has `<th scope="col">`; every chart has `role="img"` and a label; the command line has its accessible name; focus is visible on every interactive element (screenshot of focus state per component in the catalogue).

## Bundle-size budget

Checked after `vite build` by `scripts/check_bundle.mjs` (no new dependency: reads `dist/.vite/manifest.json` and gzips with Node's `zlib`):

| Chunk | Budget (gzip) |
|---|---|
| Initial (shell, registry, react, react-query, tokens) | ≤ 180 kB |
| Largest page chunk excluding charts | ≤ 60 kB |
| ECharts core + used chart types | ≤ 350 kB |
| echarts-gl | ≤ 300 kB |
| maplibre-gl (GEO only) | ≤ 300 kB |
| Fonts (woff2, 3 weights) | ≤ 120 kB |

Exceeding a budget fails CI. Raising one needs a reason in the PR body.

## CI job (`web`)

```bash
cd app/web
npm ci
npm run gen:api && git diff --exit-code src/api/schema.gen.ts   # drift check
npm run typecheck        # tsc --noEmit
npm run lint             # eslint, incl. the no-arithmetic-on-Val rule
npm test                 # vitest run (unit, component, contrast)
npm run build && node ../../scripts/check_bundle.mjs
# after FQ5:
npm run catalogue:build
npx playwright test --trace off   # e2e + visual + axe
```
