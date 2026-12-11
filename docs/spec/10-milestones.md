# 10 Milestones

Each milestone has a tracking issue that lists its issues in dependency order. The M0–M2 trackers are pinned; GitHub allows only three pinned issues per repository. Issues use the template in [CLAUDE.md](../../CLAUDE.md#issue-workflow): one agent, one PR. Issues labelled `needs-decision` wait on an item in [01-decisions.md](01-decisions.md#proposed--open).

Each milestone also has the exit criteria listed in its section, and these hold for all of them:

- CI is green on `main` with every [D24 gate](08-testing-and-ci.md) that applies so far.
- The spec is updated wherever the implementation settled an open point.
- No vendored, legacy or retired path is left half-migrated.

<!-- TRACKERS -->
| Milestone | Tracking issue | Issues |
|---|---|---|
| M0 Monorepo and CI | [#159](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/159) | 14 (incl. #363–#366 from #206) |
| M1 Engine unification | [#160](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/160) | 22 (incl. #277, #281 decided; follow-ups #360, #361) |
| M2 Data, portfolio and multi-currency | [#161](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/161) | 54 (incl. #203, #305 decided; follow-ups #359, #362; #271, #285) |
| M3 React terminal | [#162](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/162) | 42 (+3 proposed: #225–#227) |
| M4 Scheduler and jobs | [#163](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/163) | 10 |
| M5 Alerts and digest | [#164](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/164) | 6 |
| M6 AI and distribution | [#165](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/165) | 7 |
<!-- /TRACKERS -->

## M0 Monorepo and CI

**Scope:**
- The `packages/` skeleton and shared tooling.
- The CI matrix and gates.
- Subtree imports of the five repos into `legacy/` with full history.
- The Compose skeleton with Postgres 17 (dev and prod overlays).
- A secrets check.
- Archiving equityvaluationengine and equity-reserach-platform.

The root `CLAUDE.md` lands with this spec.

**Exit criteria:**
- [x] `legacy/<repo>/` exists for all five repos, and `git log -- legacy/<repo>` shows the original commits.
- [x] CI runs ruff, the per-package pytest matrix (with empty placeholder tests until extraction), import contracts and the secrets check.
- [x] `docker compose -f infra/compose.yaml -f infra/compose.dev.yaml up` starts `db` and `migrate` cleanly. Checked 2026-12-11 with FOREX_DATA_HOST_DIR set; migrate exits 0.
- [x] Both empty or learning repos are archived (equityvaluationengine and equity-reserach-platform: archived on GitHub; equity-research-platform also archived).

## M1 Engine unification

**Scope:**
- `erp_engine` becomes `packages/engine`, with golden, reference and version-bump gates.
- `dcf_core` becomes `packages/dcf-oracle`, with the cross-check gate.
- `nd_geometry` is reconciled into `packages/geometry` and calls the engine.
- `options_platform` becomes `packages/options`, with one IV solver and one quote rule.
- The classic DCF, signals and AUDIT are rebuilt on the engine.
- `backend/vendor/` is removed.
- OPM #41 and #51 are carried over.

**Exit criteria:**
- [ ] `grep -r "backend/vendor\|from vendor" backend app` returns nothing, and `backend/vendor/` is deleted.
- [ ] Every DCF number in the UI and API comes from `erp_engine` (checked by a test that patches the engine).
- [ ] All golden and reference tests and the oracle cross-check pass.
- [ ] The three nd_geometry copies are reconciled, with a version marker, and their tests pass.
- [ ] dcf-core and nd-polytope-visualizer are archived after their content is on main.

## M2 Data, portfolio and multi-currency

**Scope:**
- The Postgres schema and Alembic migrations.
- `packages/data` with provider interfaces and adapters: yfinance, FRED and economics, curves, SEC (from `m2-ingestion`), ownership, prediction markets, volatility indices, factors, identifiers and news.
- `packages/forex`.
- `packages/portfolio`: instruments, trades, lots, cash, FX to USD, P&L and orders.
- Bonds on curves, with the spread flag off.
- Option marks.
- The surface modelling pipeline.
- The `packages/geo` client and the GIS research issue.
- The JSON portfolio migration.

**Exit criteria:**
- [ ] `alembic upgrade head` builds every schema in [03](03-data-model.md) on an empty database.
- [ ] The portfolio_v2 import reconciles: trade count, per-symbol quantity, and NAV on a reference date.
- [ ] The P&L reconciliation gate passes on all fixtures in native currency and USD.
- [ ] Every adapter records `terms_checked`, has recorded-response tests, and returns provenance.
- [ ] The surface fit passes the arbitrage checks on fixtures, and falls back to raw interpolation when it fails.
- [ ] options-pricing-model, equity-research-platform and forex-research are archived after their content is on main.

## M3 React terminal

**Scope:**
- The React, TypeScript and Vite app in `app/web`.
- The design system and chart library ([O3](01-decisions.md#o3)).
- The shell: command line, registry, history and URL, back, breadcrumb, strips and title bar.
- Pages:
  - HELP, PORT, TRD and WL;
  - security VAL, OPT, SURF, DES, FA and OWN;
  - FX, RATES, WIRP, PRED, ECO, VOLS, GEO and JOBS.
- Serve the build from `api`, and retire the vanilla frontend.
- The API routes the pages need that no M2 issue owns: options chain, surface, financials and forex (#214–#217).
- Frontend test infrastructure: formatting utilities, generated API types, the contrast test, the chart theme, the component catalogue, Playwright with visual regression, and axe.

The detailed spec is in [frontend/](frontend/README.md). Its open questions (FQ1–FQ10) hold some issues at `needs-decision`.

**Exit criteria:**
- [ ] Every code in [06](06-frontend.md#code-table) marked M3 opens its page, by keyboard and by mouse.
- [ ] Browser back and forward match the history stack.
- [ ] No page shows sample data. Unavailable states render with a reason.
- [ ] The contrast test passes.
- [ ] The vanilla `frontend/` is removed, and the options lab iframe is gone.

## M4 Scheduler and jobs

**Scope:**
- The worker process and queue ([O4](01-decisions.md#o4)).
- Job definitions and run history.
- The D20 jobs: prices and FX, filings and revalue, nightly revalue and rescore, chain snapshot and surface grid, forex 15-minute pull, database backup.
- Health on `JOBS`.
- A parity window, then retiring the forex timers, `forex-app` and `options-web`.

**Exit criteria:**
- [ ] Each job runs on schedule for five trading days, with idempotent reruns.
- [ ] `JOBS` shows last and next run and the result.
- [ ] A restore from the nightly backup into a scratch database succeeds.
- [ ] A parity report is attached. The old units are disabled, not deleted, and the homeserver registries are updated.
- [ ] Only `:8080` serves the platform, and no tunnel change was needed.

## M5 Alerts and digest

**Scope:**
- The notification framework, with `NOTIFY_OUTBOUND_ENABLED=0`.
- Threshold alerts (the terminal's alerts, ported).
- TP and SL hit warnings.
- Holding warnings (expiry, concentration, stale marks, FV gap).
- The daily digest with headlines.
- The `ALRT` and `NEWS` pages.

**Exit criteria:**
- [ ] Rules raise events on fixtures.
- [ ] With the flag off, every outbound row is `suppressed` and nothing leaves the host (a test asserts no network call).
- [ ] The digest renders from stored data only.

## M6 AI and distribution

**Scope:**
- Verify the `claude -p` plan auth and flags (research).
- The MCP server with read tools and draft-only proposal tools.
- The host-side runner.
- The AI drafts page with the approval flow.
- The API adapter, disabled.
- The native-binary distribution research spike.

**Exit criteria:**
- [ ] Claude Desktop lists and calls the read tools.
- [ ] A scheduled runner session creates drafts and changes no holdings, trades or orders. A test enforces this.
- [ ] Approval applies a proposal through the normal write path.
- [ ] Both research issues report back, and their decisions are recorded in `01-decisions.md`.
