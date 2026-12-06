# Prompt for Claude Code: write the detailed frontend spec and refine the M3 issues

Paste everything below the line into a Claude Code session on `adriandelicdesouza/bloomberg-terminal`.

---

You are writing the **detailed frontend specification** for the unified investment platform, then tightening the M3 issues so that coding agents can build each page without guessing. This is planning only: write docs and edit issues. Do **not** write application code.

Adrian has approved commits and pushes. Work on branch `claude/project-thread-5ch9pb` (PR #40). Fetch it first, since others may have pushed to it. Never force-push or rewrite history.

## 0. Read first (in this order)

1. `docs/spec/design/README.md`: the **approved** look, navigation and code list. This is the source of truth. Never contradict it.
2. `docs/spec/design/terminal-mockup.dc.html`: the approved mockup source. It is an HTML template plus a JS class, with sample data only.
   - Read the markup for exact layout, panel order, column lists, colours and spacing.
   - Read the class for the command grammar (`run()`), history and back behaviour (`nav()`, `back()`), and the per-page data shapes.
3. `docs/spec/06-frontend.md`: the current frontend spec. Extend it; don't replace it.
4. `docs/spec/01-decisions.md`, especially D16 to D19a, D17, D18, D21, D22 and the open items O3 (chart library), O6 (SURF sub-tab numbering) and O17 (router and data grid).
5. `docs/spec/02-architecture.md` and `05-data-sources-and-jobs.md`, for API route groups and data cadence. Read `07-ai-framework.md` for the AI drafts UI.
6. The existing UIs you are replacing: the terminal `frontend/` (vanilla JS, including `cmdbar.js`), the options lab, `options-pricing-model`'s web app, and `forex-research`'s `app/static/`. Note every feature they have that the spec does not yet cover.
7. Issues #115 to #135 and #151 and #156 (the M3 frontend issues), plus the M3 tracking issue.

## 1. Rules that bind the frontend

- **No financial calculations in the browser.** The UI formats decimal strings from the API. Charts plot API values; they don't derive them.
- **No fake data.** Every value is `ok | unavailable | warming_up | stale` with a reason, shown visibly. Sample data appears only in fixtures and the component catalogue, labelled `SAMPLE DATA`.
- **Never use TradingView.** Charts use one library, decided in O3 (proposed: Apache ECharts plus echarts-gl).
- **Keyboard first.** Mouse parity is mandatory: every click dispatches the same command string typing would.
- **Original implementation.** Copy the approved style and layout, but use no third-party branding, names or logos.
- **Accessibility:**
  - contrast of at least 4.5:1;
  - colour never the only signal;
  - real `<table>`, `<button>` and `<a>` elements;
  - visible focus.
- **Desktop first.** State a minimum supported width. Below it the layout stacks rather than breaking.

## 2. What to write

Create `docs/spec/frontend/` with these focused files. Link them from `06-frontend.md` and `docs/spec/README.md`.

1. **`tokens.md`: design tokens**, as a table that ends up in `app/web/src/theme/tokens.ts`.
   - Colours, each named by role: background, panel, header bar, table header, label amber, value white, up, down, warning, muted, focus, the red function block, and extrapolated/unavailable shading.
   - The font stack and size scale, line heights, the spacing scale, borders, radii (likely 0), and z-layers.
   - The IV colour ramp for the surface, with its legend.
   - A contrast table for every text and background pair, with the ratio.
2. **`components.md`: component inventory.** For each component, give its purpose, props, every state (default, focus, active, disabled, loading, unavailable, stale, error), keyboard behaviour, and a11y notes. At minimum:
   - CommandLine, MessageArea, TitleBar, Subtitle;
   - QuoteStrip, PortfolioStrip;
   - FunctionTabs and SubTabs;
   - Panel with an amber header and ▾ menu;
   - NumberedRow, DataTable (sorting, column formats, numbered rows, virtualisation threshold), ValueCell (sign and arrow, up/down colour, unavailable state);
   - KeyHints, StatusBar with Breadcrumb;
   - Toggle and Selector (the SURF axis and expiry selectors);
   - FormField for trade entry;
   - Chart wrappers: LineChart, Curve, Heatmap, Surface3D, Histogram/Density, Sparkline;
   - MapEmbed for GEO;
   - Toast and Banner for "notifications paused" and "GIS unavailable";
   - EmptyState and UnavailableState.
3. **`commands.md`: command grammar and registry.**
   - A formal grammar (EBNF) for the line. It covers:
     - tickers with an optional exchange suffix;
     - `<TICKER> <FUNC>`, global codes, numeric tabs and sub-tabs (`3`, `3.2`), and numbered rows (`NN`);
     - page-local letters, and `BACK`, `94` and Esc.
   - The resolution order: page-local, then numeric, then global code, then ticker, then error.
   - The registry interface that tools use to register codes, tabs, hints and page-local keys.
   - The full code table, including planned codes and the milestone each one ships in.
   - URL mapping, history stack rules, and reload and deep-link behaviour.
   - Error messages, word for word.
4. **`pages/<CODE>.md`: one file per page.** Cover PORT, TRD, WL, the security page (VAL, OPT, SURF and sub-tabs, DES, FA, OWN), FX, RATES, WIRP, PRED, ECO, VOLS, GEO, JOBS, HELP, ALRT, NEWS and AI drafts. Each file has:
   - title bar text, subtitle and strip;
   - panels in order, each with its header text and ▾ menu items;
   - every table's columns (label, API field, format, alignment, sort, colour rule, click target) and numbered-row ranges;
   - charts (type, axes, series, legend, hover, empty state);
   - page-local keys and hints;
   - API endpoints with request and response shapes (link to the OpenAPI models where they exist; otherwise propose them and flag them for the backend issue);
   - refresh cadence, and the loading, unavailable, stale and error states;
   - which old-UI feature it replaces;
   - an ASCII wireframe at desktop width, matching the mockup's layout.
5. **`charts.md`: one chart spec.**
   - The library choice and its rationale (resolve O3, or list it as open with a recommendation).
   - A shared theme that maps tokens to the library.
   - The interaction rules: hover readouts, crosshair, zoom, and a reset with `0`.
   - The SURF 3D surface spec:
     - delta or moneyness by tenor or expiry, IV colouring and the ATM line;
     - quote dots, extrapolated-region shading, and the hover point;
     - camera defaults and the Local Vol overlay.
   - Performance budgets, such as points per series and surface grid size.
6. **`state-and-data.md`: state and data.**
   - The router choice, the data-grid choice and the store choice (resolve O17, or recommend).
   - React Query keys and stale times per route group, and WebSocket use.
   - The write flow with the API token, and optimistic or confirmed updates.
   - The tagged-union value type in TypeScript.
   - Generated OpenAPI types and the CI drift check.
   - Number and date formatting rules: decimals per field type, thousands separators, bp vs %, time zone (America/Toronto display, UTC stored), and delayed or EOD labels.
7. **`testing.md`: frontend tests.**
   - Unit tests with vitest.
   - Component catalogue: pick Ladle or Storybook, with fixtures labelled SAMPLE DATA.
   - Playwright end-to-end tests:
     - every code opens by keyboard and by mouse;
     - back, forward and reload restore state;
     - Esc behaviour.
   - Visual regression snapshots per page against fixtures.
   - axe accessibility checks.
   - The contrast test over tokens.
   - The bundle-size budget.
   - Pass `--trace off` in CI.
8. **`open-questions.md`:** every frontend choice you could not settle from the docs, each with a recommended answer. Adrian will answer these. Keep the list short and concrete.

## 3. Refine the M3 issues

- Rewrite each M3 frontend issue (#115 to #135, #151, #156) so its body links to the exact spec files and sections, lists its components and endpoints, and has acceptance criteria that can be tested: keyboard paths, mouse paths, states, and the visual snapshot.
  - Keep the existing issue template (Context, Scope, Out of scope, Files, Acceptance criteria, Tests, Depends on, Definition of done).
  - Preserve each issue's number.
- **Split** any issue too big for one agent PR. The security SURF tab will likely become shell plus controls, 3D surface, term and implied-vs-realized panels, rich/cheap and calculator, and the sub-tabs. Link new issues as dependencies, and update the M3 tracking checklist.
- **Add** issues for anything missing:
  - the component catalogue;
  - the Playwright and visual-regression harness;
  - axe in CI;
  - the token contrast test;
  - generated API types with the drift check;
  - number and date formatting utilities;
  - the chart theme wrapper.
- Label every frontend issue `area:frontend`. Use `agent-ready` only when nothing in `open-questions.md` blocks it; otherwise use `needs-decision` and name the question.

## 4. Finish

- Commit with clear messages that end with the attribution trailers, and push to the same branch.
- Update PR #40's description with a short "Frontend spec" section.
- Reply with:
  - the list of files written;
  - the issues edited, split and added, by number;
  - `open-questions.md` verbatim, so Adrian can answer them in one go.
