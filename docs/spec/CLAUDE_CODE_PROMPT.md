# Prompt for Claude Code: write the unified-platform spec and open agent-ready issues

Paste everything below the line into a Claude Code session that has access to all eight repositories under `adriandelicdesouza/`.

---

You are planning the consolidation of Adrian's finance repositories into **one investment platform** that grows inside `adriandelicdesouza/bloomberg-terminal`. Your job in this session is **planning only**:

1. Write the specification into `bloomberg-terminal`.
2. Open GitHub milestones, labels and issues sized so that one coding agent can solve each issue in one PR.

Do **not** write application code, move packages or migrate history in this session. Those things are what the issues are for.

Adrian has given full approval to commit and push as needed. Branch `claude/project-thread-5ch9pb` in bloomberg-terminal already holds approved seed files, and draft PR #40 is open on it:

- `docs/spec/design/README.md` and `docs/spec/design/terminal-mockup.dc.html`: the approved terminal design;
- `docs/spec/data-sources.md`: the approved data sources;
- `docs/spec/CLAUDE_CODE_PROMPT.md`: this prompt.

Fetch that branch and keep working on it, so the spec lands in that PR. Treat the seed files as approved: extend them, and never contradict them. Open the issues against `bloomberg-terminal`. Keep git history intact. Never force-push, and never rewrite history.

## 0. Ground yourself first (read, don't skim)

Clone or read every repo, including non-default branches where noted. Confirm or correct the facts in section 1 against the actual code. If something below is wrong, the code wins: fix the spec and mention the correction in the PR description.

- `bloomberg-terminal` (`main`): FastAPI backend plus a vanilla-JS frontend. It already vendors copies under `backend/vendor/` of `nd_geometry`, `erp_engine`, `dcf_core` and `options_platform`. It has a classic DCF, an engine audit (three engines compared), confluence signals, an options lab, portfolio v2 (ledger, holdings, stats), alerts, SQLite, a write-token and LAN trust model, and a Cloudflare tunnel.
- `equity-research-platform`: start with `main`, then `m1-engine` and `m2-ingestion`.
  - Read `MASTER_BRIEF.md`, `DECISIONS.md`, `TECHNICAL_BLUEPRINT.md` (relevant sections only), `CLAUDE.md` and `infra/`.
  - This repo is the source of `erp_engine`: Decimal arithmetic, golden tests, and validation against an independent reference.
  - It also has Docker Compose, Postgres, a React/TS shell, and SEC ingestion on the unmerged `m2-ingestion` branch.
- `options-pricing-model` (`main`): BSM, CRR, IV, surface, Greeks, the combined RND-versus-DCF-belief view, and calibration scripts.
  - It has its own copy of `nd_geometry` in `src/`, and many empty stub packages (`analytics`, `backtesting`, `flow`, `portfolio`, `risk`, `strategies`).
  - It has `docs/DECISIONS.md` and `docs/METHODOLOGY.md`.
- `nd-polytope-visualizer`: the default `master` is stale, so read `phase-29-scalable-polytope` and the `phase-2x` branches. This is the upstream of `nd_geometry`.
- `dcf-core` (`main` and `v2`): a small DCF kernel with WACC and sensitivity. The vendored copy in the terminal is older.
- `forex-research` (`main`): the EUR/USD research suite.
  - Data comes from Dukascopy into a 15m Parquet store, pulled by systemd user timers.
  - It runs a FastAPI app with an in-house canvas chart.
  - Its research harness is pre-registered walk-forward with an append-only `ledger/`.
  - Read `SPEC.md` and `docs/`.
- `equityvaluationengine`: an early learning repo with no tests. It is to be archived.
- `equity-reserach-platform`: an empty typo repo with 0 commits. It is to be archived.

## 1. Decisions already made by Adrian (approved; do not re-litigate)

Treat each of these as an **approved decision** in the spec. Record each one in a decision log with ID, decision, rationale and date (2026-12-06).

**Product**
- D1 One platform, released **private** for now. bloomberg-terminal is the host repo and the build Adrian wants to release. It must run as one platform, not a set of separate services.
- D2 Portfolio = **holdings, trades, P&L**. Every other toolset (valuation, options, geometry, signals, forex, risk) hooks into the portfolio for metrics, calculations and analytics.
- D3 Tradable asset classes: **stocks, ETFs, options, bonds, FX**, plus cash.
- D4 **Base currency USD.** The data model is multi-currency from day one. Every position, trade and cash balance keeps its native currency, and everything is converted to USD with daily FX rates for reporting.
- D5 Trades are entered **manually** through an in-house UI. There is no broker import for now.
- D6 Automated jobs run on **holdings plus a user-edited watchlist**.
- D7 **Free data only** for now: SEC EDGAR, FRED, yfinance, Dukascopy, plus the free official economic sources in D7a. Every source sits behind a provider interface so a paid feed can be added later. Adding one needs Adrian's approval.
  - SEC covers US filers only. Non-US names need manual input or are flagged.
  - SEC requires a contact User-Agent, which goes in env or a git-ignored file, never in code.

- D7a **Economic data.** The terminal already pulls about 20 FRED series by CSV without a key, including FEDFUNDS, CPI, UNRATE, GDP, DGS2, T10Y2Y, core PCE, breakevens, payrolls, claims, VIX, HY spread, the dollar index, WTI, M2 and retail sales. It also pulls the Bank of Canada policy rate (Valet).

  An `economics` provider layer standardises these and adds, behind the same series interface (id, source, frequency, units, vintage, timestamp):
  - the FRED API (free key; full catalogue and ALFRED vintages);
  - the full Treasury yield curve (FRED and Treasury Fiscal Data);
  - BLS, BEA, Bank of Canada Valet, StatCan, ECB, World Bank and IMF;
  - EIA (free key) for energy.

  The `ECO` page shows dashboards and charts of any series. Engines read rates and curves only through this layer.
- D7c **More free data sources.** Agents must verify the current terms, rate limits and endpoints for each one before building, and must drop any source whose terms forbid this use.
  - **Prediction markets** (read-only market data, no trading):
    - Kalshi public REST: `https://external-api.kalshi.com/trade-api/v2`. The markets, events, series and orderbook endpoints need no auth. Responses are cached, and prices lag by a few seconds.
    - Polymarket Gamma API (`https://gamma-api.polymarket.com`) for market discovery and the CLOB API (`https://clob.polymarket.com`) for prices and books. Public reads need no auth.
  - **Rate probabilities**: the FOMC decision markets on Kalshi and Polymarket, NY Fed reference rates (EFFR, SOFR), and the Atlanta Fed Market Probability Tracker (SOFR-options-implied, updated daily) as a cross-check. CME's FedWatch API is paid, so it's out.
  - **Fundamentals and ownership**: SEC XBRL companyfacts and frames, 13F institutional holdings, Form 4 insider transactions, FINRA short interest, and Damodaran's datasets (ERP, industry betas).
  - **Volatility**: Cboe index data (VIX, VIX9D, VIX3M, VIX6M, SKEW) and the daily chain snapshots the platform stores itself.
  - **Positioning and factors**: the CFTC Commitments of Traders (public API) and the Ken French factor library.
  - **Identifiers and news**: OpenFIGI (free key) and GDELT.
  - **Not available free**: options flow (sweeps and blocks, which need trade prints), real-time quotes, and full historical option chains. Label these as unavailable in the UI and never fake them.
- D7b **GIS: `adriandelicdesouza/geospatial-intelligence`.** Read it fully: `README.md`, `docs/ARCHITECTURE.md`, `docs/DESIGN.md`, `docs/adr/` and `docs/AGENT_RUNBOOK.md`.

  What it is: a single-user US geospatial app.
  - **Storage**: PostGIS 16 with boundaries (state, county, tract, block group) and a long-format `indicator_value` table holding about 88 indicators.
  - **Ingest**: ACS, FRED regional, CDC, FBI crime, elections, LODES commutes, HPMS interstates, ERA5 weather, and live USGS, NIFC and NWS hazards.
  - **Scoring**: a scoring engine for risk and opportunity scores.
  - **API**: FastAPI serving MVT tiles, breaks, series, correlate, live events and news.
  - **Web**: TypeScript with MapLibre.
  - **Deployment**: its own two-container Compose on the homeserver.

  Decided 2026-12-06:
  - **GIS stays a separate service** that the platform calls over HTTP. This is the one deliberate exception to D1's "one platform".
    - Do not merge its repo, database or Compose file.
    - Do not archive it.
  - Build a typed client in `packages/geo` covering all of its API: layers, tiles, breaks, periods, feature, series, correlate, live events, news, search, commute and interstates.
  - Configuration: a base URL and an auth setting, read from env.
  - Behaviour: timeouts, caching, and graceful degradation when it is down. The `GEO` page and dependent panels show "GIS unavailable", never fake data.
  - The `GEO` page embeds its map, or renders its MVT tiles with MapLibre, inside the terminal chrome.
  - **Relevance is unknown, so everything is callable** and nothing is hard-wired. Create one `research` issue to evaluate, with real data, which links matter for the portfolio, and to report back before any feature work:
    - hazards near holdings;
    - regional economics on `ECO`;
    - county risk for municipal bonds;
    - correlate run against returns;
    - local news.
  - **Company locations (assumption, Adrian undecided):** start with the headquarters address from SEC filings, and allow manual extra locations per instrument. Flag this as an open decision.

**Valuation and analytics**
- D8 There is **one authoritative valuation engine: `erp_engine`**.
  - `nd_geometry` keeps belief distributions, polytopes and the combined view, but must call `erp_engine` for DCF values instead of running its own DCF.
  - `dcf_core` survives only as a **test oracle** (cross-check).
  - The terminal's classic DCF is rebuilt on `erp_engine`.
  - The equityvaluationengine DCF is dropped.
- D9 Bonds are priced from yield, coupon and maturity using **FRED Treasury curves**. A credit-spread input is built but **feature-flagged off**.
- D10 Options are marked from free chains (yfinance), falling back to the model (BSM or CRR) when quotes fail the shared quote-acceptance rule.
- D11 **forex-research is in.** It becomes a package and its research rules stay intact: no lookahead, purged walk-forward, sealed test blocks, append-only ledger, and the pre-registered pass bar. Portfolio FX trades are separate from the research suite, and the research suite never books P&L.

**Architecture**
- D12 Monorepo layout inside bloomberg-terminal. Each package under `packages/` is pip-installable and carries its own tests:
  - `packages/engine`: erp_engine.
  - `packages/geometry`: nd_geometry, merged from the newest upstream branch and options-pricing-model's copy.
  - `packages/options`: options_platform.
  - `packages/forex`: fxdata and research.
  - `packages/portfolio`: ledger, lots, P&L, multi-currency, orders.

  The rest of the layout:
  - `app/` holds the API, the scheduler/worker and the React frontend.
  - `backend/vendor/` is deleted once the packages replace it.
- D13 Runtime: **FastAPI** API plus **one scheduler/worker process**, both from one Docker Compose file.
  - **Postgres** is the system of record.
  - forex keeps **Parquet** for bars.
  - Shipping native binaries (to drop the homeserver dependency and harden the app design) is **an investigation only**, as a research issue in the last milestone.
- D14 **Docker Compose** deployment, reusing equity-research-platform's `infra/` patterns where they fit. Dev and prod use separate profiles.
- D15 **React + TypeScript** frontend.

**Frontend design**
- D16 Look: a classic professional-terminal style. These are Adrian's choices from a reference screenshot; build an original implementation with no third-party branding:
  - **Background**: pure black.
  - **Labels**: amber (#FFA028), with row numbers in the form `11) Field`.
  - **Values**: white.
  - **Changes**: green (#2EE85A) for up and red (#FF3B3B) for down, always with a sign or arrow so colour is not the only cue.
  - **Panel headers**: amber background bars with black bold text and a ▾ dropdown marker.
  - **Table column headers**: dark-grey background (#2B2B2B).
  - **Font**: compact monospace, tight line height, dense.
  - **Security quote strip**: a two-line strip at the top of every security page.
    - Line 1: ticker and exchange, currency, an arrow with last price and change, bid/ask with venue letters, and bid x ask size.
    - Line 2: `At` time, `Vol`, `O`, `H`, `L` and `Val` (traded value).
    - Non-security pages show a matching portfolio strip (NAV, day P&L, total P&L, cash, key rates).
  - **Title bar**: an amber block on the left with the security or context name ("AAPL US Equity"), numbered menu actions (`95) Export`, `96) Settings`), and a red block on the right naming the current function ("Valuation").
  - **Subtitle**: the company name and identifier in amber.
  - **Function tabs**: inside a function, a row of numbered grey tabs (`1) Valuation 2) Options 3) Vol Surface …`). The active tab is lighter. Typing the number opens that tab.
- D17 **Command-line navigation.** A command line at the top opens pages by mnemonic codes:
  - A bare ticker (`AAPL`) opens the security page.
  - `<TICKER> OPT`, `<TICKER> FA` and `<TICKER> GP` open tabs.
  - `<TICKER> FA` opens company fundamentals from filings (statements, ratios, 13F ownership, Form 4 insiders, short interest), with every cell linked to its filing and tag. `<TICKER> SURF` opens the volatility surface.
  - `RATES` opens the Treasury curve (today, 1W ago, 1Y ago) and key rates and spreads, each with its source. `WIRP` shows Fed rate probabilities meeting by meeting: implied rate, P(cut, hold, hike), Kalshi and Polymarket side by side, and a flag when the venues disagree by more than 5 points. `PRED` lists economics and policy prediction markets, each linked to the related page. `VOLS` is the vol rich/cheap screener.
  - `PORT` opens the portfolio, `TRD` trades and orders, `WL` the watchlist, `FX` forex research, `ECO` economic data, `JOBS` scheduler and health, `ALRT` alerts, `HELP` the code list.

  **Mouse works too**: every tab, numbered row, table link, toggle and code in HELP is clickable and does exactly what typing it would do. `94) Back` in the title bar goes back. There are **no global tab bars or button rows**: the command line is the only way to move between functions. Numbered tabs exist only inside a function (D16). The command line shows **no placeholder or autocomplete suggestions**. Pages show their available codes as hint text. **Back navigation is required.** `BACK` goes to the previous page, and so does Esc on an empty command line (Esc on a non-empty line clears it). The app keeps a page history stack, and a breadcrumb of recent pages shows in the status bar. Browser back and forward must stay in sync with that stack through the URL. Codes live in one registry so new tools register their own codes. The design reference is Adrian's approved mockup, "Terminal command-line mockup": https://claude.ai/artifact/2hpVmMcNjMAa6A12Tn3wyR. Describe it in the spec in words, because agents may not be able to open it.
- D18 Charts: **never use TradingView** or its libraries. forex-research's "no third-party frontend code" rule is **overridden**. Pick a maintained open-source chart library (for example uPlot or Apache ECharts) in the design-system issue.
- D19 Text contrast is at least 4.5:1. Colour is never the only signal.

- D19a **Volatility surface page (`<TICKER> SURF`, tab 3 of a security).** The layout follows Adrian's reference screenshot:
  - **Sub-tabs**: `3.1) Vol Table`, `3.2) 3D Surface`, `3.3) Term`, `3.4) Skew`, `3.5) Dividends`, `3.6) Prices`.
  - **Control row**:
    - an axis selector, Moneyness or Delta (`M` toggles);
    - Listed Expiries or constant-maturity Tenors (`E` toggles);
    - checkboxes for Local Vol, Strikes and Match Scales;
    - Source, Side (Bid, Mid or Ask) and As-of date and time.
  - **Header**: IV30, IV rank and IV percentile.
  - **Key hints row**: `C` chain, `P` price, `M` axis, `E` expiries, `0` reset view, `T` stored dates.
  - **Main panel**: an interactive 3D surface (axis by tenor by IV), with raw quote IVs as dots on the fitted surface.
  - **Two linked side charts**: "Volatility vs. Term" at a selectable moneyness or delta (default ATM, 100%), and the smile at a selectable term (default 3M).
  - **Surface rendering**: coloured by IV level, green to red, with a legend. The ATM line is highlighted and hovering shows the value at a point.
  - **Further panels**:
    - Term structure: Contango or Backwardation, the 3M/30D ratio, and a tenor table.
    - Implied vs realized: IV30, IV90, HV20, IV-HV and IV30/IV90, with a 1Y history chart.
    - A rich/cheap table across holdings and watchlist: IV30, IV rank, IV percentile, rich/cheap, the 30-90 term spread, 25D skew, HV20, and IV/HV.
    - An option calculator (European BS or American CRR) giving price and Greeks.

    These panel elements come from a second reference screenshot. Adrian wants its elements only, not its visual style.
  - **Tenor axis**: 1M to 10Y. Listed equity options rarely go past about 2.5Y, so any region beyond the last listed expiry is extrapolated and must be shaded and labelled as such, never shown as observed.
  - **Local Vol**: derived from the fitted implied surface (Dupire), and only from an arbitrage-free fit.
  - **As-of**: reads stored surfaces, so history begins at the first daily snapshot.

  **Modelling (approved by Adrian, 2026-12-06).** Record these in the decision log. Make each one a config setting where that's practical.
  - Purposes (all approved), in build order:
    1. display;
    2. marks for option holdings when quotes fail;
    3. signals (skew, term, IV rank);
    4. feeding the price-density view;
    5. portfolio risk and scenarios.
  - Fit: SVI per expiry with no-butterfly and no-calendar-arbitrage constraints (SSVI acceptable), with raw quote IVs overlaid. Keep the existing raw-interpolation view as a fallback.
  - Coordinates: fit in log-forward-moneyness against time. Display in % moneyness or delta.
  - **Inputs are granular, per expiry and per contract. Never use one flat input.**
    - **Forward**: implied per expiry from put-call parity on the near-ATM strike pairs, with a robust fit across strikes. Store each expiry's forward, the strikes it used and its residual.
    - **Rates**: the Treasury curve interpolated to each expiry's exact year fraction, with the curve date recorded.
    - **Dividends**: a discrete schedule of projected cash dividends with ex-dates, built from history and announced dividends, and fed to the CRR tree. Also show the dividend each expiry's forward implies, and flag gaps between the two. The Dividends sub-tab shows both.
    - **Borrow cost**: the parity-implied carry left after rates and dividends. Show it, and flag hard-to-borrow names.
    - **American quotes**: de-Americanised per contract with the CRR tree using the discrete dividends, to get a European-equivalent IV before fitting. Show the early-exercise premium.
    - **Provenance**: each input shows its source and timestamp on the page.
  - Stored grid: daily, for holdings, watchlist, SPY and QQQ. Expiries 1W, 1M, 2M, 3M, 6M and 1Y, crossed with deltas 10P, 25P, 50, 25C and 10C, plus the fit parameters.
  - Derived metrics:
    - ATM term structure;
    - 25D risk reversal and butterfly;
    - IV rank and percentile (marked as warming up until 1Y of history exists);
    - IV vs HV;
    - expected move per expiry;
    - the price density per expiry from the fitted surface.

**Automation and outputs**
- D20 Approved schedule (times are America/Toronto; make them configurable):
  - Prices and FX: daily after the close.
  - Filings: checked daily, with affected names revalued when something new arrives.
  - Holdings and watchlist: revalued and signals rescored nightly.
  - Option chains: snapshotted daily.
  - Forex: pulled every 15 minutes while FX is open, keeping its existing schedule.
  - Database: backed up nightly.
- D21 Outputs go to the **dashboard only** at first. Later milestones add:
  - threshold alerts;
  - TP and stop-loss hit warnings ("order filling and closing" means warnings when a TP or SL level is crossed, not broker execution);
  - holding warnings;
  - a daily digest paired with headlines.

  **Outbound notifications ship disabled** behind a flag. There must be no email or push during development.

**AI**
- D22 The AI framework is **MCP-based**, built on two parts:
  - (a) An **MCP server** inside the platform. Its tools read portfolio, valuations, signals, filings and jobs, and it has proposal tools that write *drafts* only. It is usable from Claude Desktop.
  - (b) A built-in **AI runner** that the scheduler can call. It starts a headless Claude Code session (`claude -p`) on **Haiku 5.5 (`claude-haiku-5-5`) at low effort**, with the platform's MCP server attached, so Claude can go back and forth with the tools to run analyses and propose adjustments.

  It uses Adrian's **Claude Pro login, not the API**. As of 2026-12-06, `claude -p` and the Agent SDK signed in with a plan draw from the subscription's usage limits (support.claude.com article 15036540). Verify this, and verify the exact CLI flags for model, effort and MCP config, before building.

  Constraints:
  - AI writes narratives and proposals only. **It never produces authoritative numbers and never changes holdings or trades without Adrian approving a draft.**
  - An **API-key provider adapter** is defined behind the same interface but disabled. Document what it would take to enable it.
  - The spec must state the limits: plan usage caps, single user, and the machine must be signed in to Claude Code. It must also cover how the runner authenticates from inside Docker (for example, running on the host versus mounting credentials). If plan-based automation turns out not to be workable, say so plainly and make the API path the primary design.

**Process**
- D23 Migration keeps **full git history**. Import each source repo into `packages/<name>` with `git subtree add` (or `git filter-repo` plus a merge). Afterwards, **archive** the absorbed repos: options-pricing-model, dcf-core, nd-polytope-visualizer, equity-research-platform and forex-research. Archive equityvaluationengine and equity-reserach-platform too. Archive only after their content is in main, and never delete them.
- D24 Test gates in GitHub Actions, run on every PR:
  - pytest per package plus ruff;
  - erp_engine golden values unchanged unless `erp_engine/version.py` is bumped;
  - a cross-check that dcf_core and erp_engine agree on shared end-of-period cases within a stated tolerance;
  - forex causality, no-lookahead and ledger tests preserved;
  - portfolio P&L reconciliation tests (trades → lots → positions → P&L → USD totals);
  - frontend type-check, lint and unit tests.
- D25 Agents have full approval to commit and push on their branches and open PRs. Merging to `main` stays with Adrian unless he says otherwise.

**Carried over from equity-research-platform's rules (still binding)**
- Python for all authoritative financial calculations, and exact Decimal in the engine.
- No Excel formula engine.
- Never fabricate financial data or sources. Every input keeps its source and timestamp.
- Server protection: do not touch unrelated Docker containers, the Cloudflare Tunnel, Tailscale, firewall or system config without approval. No sudo, and do not expose internal services.
- Never commit `.env` or secrets.
- That repo's bans on "portfolio management" and "AI" are **superseded by D2 and D22** for the unified platform. Say so explicitly in the spec.

## 2. Write the spec

Create these under `docs/spec/` in bloomberg-terminal, and keep each file focused:

- `00-overview.md`: purpose, users (Adrian, private), scope in and out, non-goals (no broker execution, no paid data, no Excel engine), and a glossary.
- `01-decisions.md`: D1 to D25 as an approved-decision log, plus a separate **Proposed / open** section for anything you had to assume. Mark assumptions clearly. Examples:
  - lot method: FIFO with an average-cost view; US-style, since the base is USD;
  - exact job times;
  - choice of chart library;
  - choice of job queue (procrastinate was proposed in equity-research-platform; APScheduler is an alternative).
- `02-architecture.md`:
  - monorepo layout and package boundaries;
  - the dependency direction (app → packages; portfolio → engine/options/geometry via interfaces; nothing depends on app);
  - processes, the Compose services, configuration and secrets;
  - the security model (keep the terminal's write-token and LAN/Tailscale trust model and the Cloudflare Access option);
  - the binary-distribution investigation as an open question.
- `03-data-model.md`: Postgres schema at entity level.
  - Core entities: instruments (equity, etf, option, bond, fx pair, cash), with identifiers and currency; accounts; trades; lots; positions (derived); cash ledger; corporate actions and dividends; orders with TP and SL levels; daily prices; daily FX rates; yield curves; filings and facts; valuations (engine version, input hash, inputs with source and timestamp); signals; watchlist; jobs and job runs; alerts and notifications (with a disabled flag); AI drafts.
  - Also describe how forex Parquet sits alongside.
- `04-engines-and-analytics.md`:
  - how erp_engine becomes the single valuation path;
  - how nd_geometry calls it;
  - how dcf_core serves as the oracle;
  - options pricing and marks, bond pricing, and portfolio analytics (P&L, exposure by class and currency, risk);
  - the three-engine AUDIT reframed around erp_engine.
- `05-data-sources-and-jobs.md` (build on `data-sources.md`, which stays the source list): the provider interfaces; each source's limits, terms and fallbacks; the schedule from D20; idempotency, retries, backfill; data-quality flags.
- `06-frontend.md` (build on `design/README.md`, which stays the source of truth for the look and the codes):
  - design principles from D16 to D19;
  - the command-code registry and the full initial code table;
  - a page inventory with each page's panels (describe the mockup screens PORT, `<TICKER>` VAL/OPT, TRD, FX, JOBS, HELP);
  - keyboard behaviour, state handling and API contracts;
  - porting the forex chart and options pages.
- `07-ai-framework.md`: D22 in full, covering the MCP tool list, the runner, the draft and approval flow, guardrails, the provider interface, the API adapter, and limits.
- `08-testing-and-ci.md`: D24 plus fixtures, golden-file policy and coverage expectations.
- `09-migration-plan.md`: the step-by-step history-preserving import (D23), reconciling the three `nd_geometry` copies and the two dcf_core versions, SQLite to Postgres data migration for the existing portfolio, the cutover from the separate forex and options services and ports to the single platform, and the archive steps.
- `10-milestones.md`: the milestone plan from section 3, with exit criteria.

Also add a short `docs/spec/README.md` index. Link the spec from the root README. Add an agent-facing `CLAUDE.md` at the repo root that encodes the binding rules, the issue workflow and the test gates. Follow the house style of the existing docs: plain, factual, no marketing.

## 3. Milestones, labels and issues

Create GitHub milestones:

- **M0 Monorepo and CI**: package skeleton, subtree imports with history, CI gates, Compose skeleton with Postgres, a root CLAUDE.md, and archiving equityvaluationengine and equity-reserach-platform.
- **M1 Engine unification**: erp_engine as `packages/engine`; nd_geometry reconciled and calling erp_engine; dcf_core as oracle; classic DCF and signals rebuilt on the engine; `backend/vendor/` removed.
- **M2 Data, portfolio and multi-currency**: Postgres schema and migrations; provider interfaces (SEC with the `m2-ingestion` work, FRED, yfinance, Dukascopy); instruments, trades, lots, P&L in USD; bonds on FRED curves (spread flag off); option marks; SQLite portfolio migration.
- **M3 React terminal**: shell, command line and code registry, design system and chart library, then PORT, TRD, security page (VAL and OPT first), WL, FX, JOBS and HELP pages ported from the old UIs.
- **M4 Scheduler and jobs**: worker, the D20 jobs, job-run history, health page, backups; retire the forex systemd timers and the separate services once parity is shown.
- **M5 Alerts and digest**: threshold alerts, TP and SL hit warnings, holding warnings, and a daily digest with headlines, all with sending **disabled by default**.
- **M6 AI and distribution**: MCP server, `claude -p` runner, AI drafts UI, disabled API adapter, and the binary-distribution research spike.

Labels: `agent-ready`, `needs-decision`, `research`, `migration`, plus one per area (`area:engine`, `area:geometry`, `area:options`, `area:forex`, `area:portfolio`, `area:data`, `area:jobs`, `area:frontend`, `area:ai`, `area:infra`, `area:ci`).

Issue rules:
- **One agent, one PR.** Aim for a change that touches a few files and has its own tests. Split anything bigger.
- Every issue body uses this template:
  - **Context**: why the issue exists, with links to the spec sections.
  - **Scope**: what is in.
  - **Out of scope**: what is not.
  - **Files likely touched**.
  - **Acceptance criteria**: checkboxes that are testable.
  - **Tests required**.
  - **Depends on**: issue numbers.
  - **Definition of done**: CI green, docs updated, and NEXT_SESSION/handoff notes if the repo uses them.
- Create issues in dependency order so `Depends on` can cite real numbers. Add a pinned tracking issue per milestone with a checklist of its issues in order.
- Use `needs-decision` (not `agent-ready`) for anything that depends on an open item in `01-decisions.md`, and put the question in the issue.
- Do not create issues that duplicate existing open issues in the source repos. Read those repos' open issues, carry forward the ones still relevant (for example options-pricing-model #8, #17, #41, #42 and #43, and the terminal's working-capital gap), and link the originals.

## 4. Finish

- Push to the same branch, then update the existing PR: retitle it "Spec: unified investment platform" and mark it ready for review. Its description summarises the spec, lists any corrections to section 1 you made from the code, and links the milestone tracking issues.
- Reply with:
  - the PR link;
  - the count of issues per milestone;
  - the list of open decisions Adrian still needs to answer.
