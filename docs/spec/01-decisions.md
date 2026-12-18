# 01 Decisions

This file has three parts:

- [Approved decisions](#approved-decisions): D1–D29. Adrian approved them on 2026-12-06 (D26–D29 from open items, same day). Do not re-open them in issues or PRs. A change needs Adrian's explicit approval and a new dated entry here.
- [Proposed / open](#proposed--open): assumptions the spec had to make. Issues that depend on one of them carry the `needs-decision` label until Adrian answers.
- [Corrections from the code](#corrections-from-the-code): places where the planning prompt disagreed with the repositories. The code won.

The seed files [data-sources.md](data-sources.md) and [design/README.md](design/README.md) are approved too. This spec extends them and does not contradict them. Where the seed and a decision below disagree, the conflict is listed under Proposed / open instead of being resolved silently.

## Approved decisions

All entries are dated 2026-12-06.

### Product

<a id="d1"></a>
**D1. One platform, private.**
- bloomberg-terminal is the host repository and the build to release. It runs as one platform, not as separate services.
- The one deliberate exception is GIS ([D7b](#d7b)).
- *Rationale:* one deployment, one UI and one data model instead of four apps on four ports.

<a id="d2"></a>
**D2. Portfolio at the centre.**
- The portfolio is holdings, trades and P&L.
- Every other toolset hooks into it for metrics, calculations and analytics: valuation, options, geometry, signals, forex, rates, economics and risk.
- *Rationale:* the tools are useful in proportion to how they inform positions.

<a id="d3"></a>
**D3. Asset classes.**
- Stocks, ETFs, options, bonds and FX, plus cash.
- *Rationale:* this covers what Adrian holds or plans to hold.

<a id="d4"></a>
**D4. Base currency USD, multi-currency from day one.**
- Every position, trade and cash balance keeps its native currency.
- Totals are converted to USD with daily FX rates for reporting.
- *Rationale:* holdings include CAD names today. Retrofitting currency later is expensive.

<a id="d5"></a>
**D5. Manual trade entry.**
- Trades are entered through an in-house UI. There is no broker import for now.
- *Rationale:* single user, low trade volume, and no broker API dependency.

<a id="d6"></a>
**D6. Job universe.**
- Automated jobs run on holdings plus a user-edited watchlist.
- *Rationale:* this bounds data volume and free-API usage.

<a id="d7"></a>
**D7. Free data only, behind provider interfaces.**
- The free sources are SEC EDGAR, FRED, yfinance, Dukascopy and the sources in D7a and D7c.
- Every source sits behind a provider interface so a paid feed can be added later. Adding one needs Adrian's approval.
- SEC covers US filers only. Non-US names need manual input or are flagged.
- The SEC contact User-Agent goes in env or a git-ignored file, never in code.
- *Rationale:* zero running cost, with the interface keeping an upgrade path open.

<a id="d7a"></a>
**D7a. Economic data layer.**
- The terminal already pulls about 20 FRED series by keyless CSV and the Bank of Canada policy rate (Valet V39079). See [corrections](#corrections-from-the-code) for the exact list.
- An `economics` provider layer standardises them behind one series interface: id, source, frequency, units, vintage and timestamp.
- It adds:
  - the FRED API (free key; full catalogue and ALFRED vintages);
  - the full Treasury curve (FRED and Treasury Fiscal Data);
  - BLS, BEA, Bank of Canada Valet, StatCan, ECB, World Bank and IMF;
  - EIA (free key).
- The `ECO` page shows dashboards and charts of any series.
- Engines read rates and curves only through this layer.
- *Rationale:* one way to get any series, with vintages for honest backtests.

<a id="d7b"></a>
**D7b. GIS stays a separate service.**
- `geospatial-intelligence` is a single-user US geospatial app: PostGIS 16, ACS and other ingest, a scoring engine, FastAPI serving MVT tiles, a TypeScript and MapLibre web app, and its own two-container Compose.
- The platform calls it over HTTP. Its repo, database and Compose stay separate, and it is not archived.
- A typed client in `packages/geo` covers its whole API: layers, tiles, breaks, periods, feature, series, correlate, live events (and status and by-id), news, search, commute, interstates (and their tiles and breaks), and health.
  - Configuration is a base URL and an auth setting from env.
  - It uses timeouts, caching and graceful degradation. When GIS is down, the `GEO` page and dependent panels show "GIS unavailable", never fake data.
- The page embeds its map, or renders its MVT tiles with MapLibre, inside the terminal chrome.
- Nothing is hard-wired. One `research` issue evaluates with real data which links matter: hazards near holdings, regional economics on `ECO`, county risk for municipal bonds, correlate against returns, and local news. It reports back before any feature work.
- Company locations are an open item ([O5](#o5)).
- *Rationale:* GIS has its own data scale (PostGIS, about 265 indicators) and its own release cadence.

<a id="d7c"></a>
**D7c. Additional free sources.**
- Agents verify current terms, rate limits and endpoints before building, and drop any source whose terms forbid this use.
- **Prediction markets** (read-only market data, no trading):
  - Kalshi public REST `https://external-api.kalshi.com/trade-api/v2`. The markets, events, series and orderbook endpoints need no auth, and data is cached with a few seconds' lag.
  - Polymarket Gamma `https://gamma-api.polymarket.com` (discovery) and CLOB `https://clob.polymarket.com` (prices and books).
- **Rate probabilities:**
  - Kalshi and Polymarket FOMC markets;
  - NY Fed EFFR and SOFR;
  - the Atlanta Fed Market Probability Tracker as a cross-check.
  - CME FedWatch API is paid, so it is excluded.
- **Fundamentals and ownership:** SEC XBRL companyfacts and frames, 13F, Form 4, FINRA short interest, and Damodaran datasets (ERP, industry betas).
- **Volatility:** Cboe indices (VIX, VIX9D, VIX3M, VIX6M, SKEW) and the platform's own daily chain snapshots.
- **Positioning and factors:** CFTC Commitments of Traders and the Ken French data library.
- **Identifiers and news:** OpenFIGI (free key) and GDELT.
- **Not available free:** options flow, real-time quotes and full historical option chains. These are labelled unavailable and never faked.
- *Rationale:* broad coverage at no cost, with each source independently droppable.

### Valuation and analytics

<a id="d8"></a>
**D8. One authoritative valuation engine: `erp_engine`.**
- `nd_geometry` keeps belief distributions, polytopes and the combined view, but calls `erp_engine` for DCF values.
- `dcf_core` survives only as a test oracle.
- The terminal's classic DCF is rebuilt on `erp_engine`.
- The equityvaluationengine DCF is dropped.
- *Rationale:* there are four DCF implementations today, and they disagree (see `docs/PROJECT_ASSESSMENT.md`). Only `erp_engine` has Decimal arithmetic, golden tests and an independent reference.

<a id="d9"></a>
**D9. Bonds.**
- Bonds are priced from yield, coupon and maturity using FRED Treasury curves.
- A credit-spread input is built but feature-flagged off.
- *Rationale:* a free curve is available, and a free credit-spread source is not.

<a id="d10"></a>
**D10. Option marks.**
- Options are marked from free chains (yfinance).
- They fall back to the model (BSM or CRR) when quotes fail the shared quote-acceptance rule.
- *Rationale:* free quotes are often stale or one-sided.

<a id="d11"></a>
**D11. forex-research is in.**
- It becomes a package, and its research rules stay intact: no lookahead, purged walk-forward, sealed test blocks, an append-only ledger and the pre-registered pass bar.
- Portfolio FX trades are separate from the research suite. The research suite never books P&L.
- *Rationale:* keep the research honest while putting its data and chart in the one UI.

### Architecture

<a id="d12"></a>
**D12. Monorepo inside bloomberg-terminal.**
- Each package is pip-installable and carries its own tests:
  - `packages/engine` (erp_engine);
  - `packages/geometry` (nd_geometry, reconciled);
  - `packages/options` (options_platform);
  - `packages/forex` (fxdata and research);
  - `packages/portfolio` (ledger, lots, P&L, multi-currency, orders).
- `app/` holds the API, the scheduler/worker and the React frontend.
- `backend/vendor/` is deleted once the packages replace it.
- See [O13](#o13) for the extra packages this spec proposes.
- *Rationale:* clear boundaries and independent tests in one repo with one CI.

<a id="d13"></a>
**D13. Runtime.**
- A FastAPI API plus one scheduler/worker process, both from one Docker Compose file.
- Postgres is the system of record. forex keeps Parquet for bars.
- Shipping native binaries is an investigation only (a research issue in M6).
- *Rationale:* the smallest set of processes that separates request serving from batch work.

<a id="d14"></a>
**D14. Docker Compose deployment.**
- Reuse equity-research-platform's `infra/` patterns where they fit.
- Dev and prod are kept separate. ERP implements this with overlay files, not Compose profiles; see [corrections](#corrections-from-the-code) item C7.
- *Rationale:* proven on the same homeserver.

<a id="d15"></a>
**D15. Frontend: React and TypeScript.**
- *Rationale:* typed API contracts, testable components, and the ERP precedent (React 19, TS, Vite).

### Frontend design

<a id="d16"></a>
**D16. Look: a classic professional-terminal style.**
- This is an original implementation with no third-party branding.
- **Colours:** pure black background; amber labels (#FFA028) with `11) Field` row numbers; white values.
- **Changes:** green (#2EE85A) up and red (#FF3B3B) down, always with a sign or arrow.
- **Panel headers:** amber bars with black bold text and a ▾ marker.
- **Table column headers:** dark grey (#2B2B2B).
- **Font:** compact monospace, dense.
- **Two-line security quote strip:**
  - Line 1: ticker and exchange, currency, an arrow with last price and change, bid/ask with venue letters, and bid x ask size.
  - Line 2: `At`, `Vol`, `O`, `H`, `L`, `Val`.
  - Non-security pages show a portfolio strip (NAV, day P&L, total P&L, cash, key rates).
- **Title bar:** an amber context block, numbered menu actions (`94) Back`, `95) Export`, `96) Settings`), and a red function block.
- **Subtitle:** the company name and identifier in amber.
- **Function tabs:** numbered grey tabs inside a function, with the active tab lighter; typing the number opens the tab.
- *Rationale:* Adrian's choices from a reference screenshot. Details are in [design/README.md](design/README.md).

<a id="d17"></a>
**D17. Command-line navigation.**
- A command line at the top opens pages by mnemonic codes. The code table is in [06-frontend.md](06-frontend.md#code-table).
- Mouse works too: every tab, numbered row, table link, toggle and HELP code is clickable, and does exactly what typing it would do.
- There are no global tab bars or button rows. There is no placeholder or autocomplete. Pages show their available codes as hint text.
- **Back navigation is required:**
  - `BACK`, `94`, or Esc on an empty line go back. Esc on a non-empty line clears it.
  - A page history stack is kept in sync with browser back and forward through the URL.
  - A breadcrumb of recent pages shows in the status bar.
- Codes live in one registry, and new tools register their own.
- The reference is the approved mockup ([design/README.md](design/README.md)), described in words in [06-frontend.md](06-frontend.md).
- *Rationale:* fast keyboard use, one way to move, and nothing to learn twice.

<a id="d18"></a>
**D18. Charts.**
- Never use TradingView or its libraries.
- forex-research's "no third-party frontend code" rule is overridden.
- A maintained open-source chart library is chosen in the design-system issue ([O3](#o3)).
- *Rationale:* licensing, and one chart stack across pages.

<a id="d19"></a>
**D19. Accessibility.**
- Text contrast is at least 4.5:1.
- Colour is never the only signal.
- *Rationale:* legibility on a dense black UI.

<a id="d19a"></a>
**D19a. Volatility surface page (`<TICKER> SURF`, security tab 3).**

The layout follows Adrian's reference screenshot:
- **Sub-tabs:** see [O6](#o6) for numbering.
- **Control row:**
  - axis selector, Moneyness or Delta (`M`);
  - Listed Expiries or Tenors (`E`);
  - Local Vol, Strikes and Match Scales;
  - Source, Side (Bid/Mid/Ask) and As-of.
- **Header:** IV30, IV rank and IV percentile.
- **Key hints:** `C` chain, `P` price, `M` axis, `E` expiries, `0` reset view, `T` stored dates.
- **Main panel:** an interactive 3D surface (axis by tenor by IV), with raw quote IVs as dots.
- **Linked side charts:** vol versus term at a chosen moneyness or delta (default ATM 100%), and the smile at a chosen term (default 3M).
- **Rendering:** coloured green to red by IV with a legend. The ATM line is highlighted, and hover shows the value.
- **Further panels:** term structure (contango/backwardation, 3M/30D, tenor table), implied versus realized (IV30, IV90, HV20, IV−HV, IV30/IV90, 1Y history), a rich/cheap table across holdings and watchlist, and an option calculator (European BS or American CRR, price and Greeks). These panels take elements only from a second screenshot, not its style.
- **Tenor axis:** 1M–10Y. Any region beyond the last listed expiry is extrapolated, and is shaded and labelled as such.
- **Local Vol:** Dupire, computed only from an arbitrage-free fit.
- **As-of:** reads stored surfaces, so history begins at the first daily snapshot.

Modelling sub-decisions (each a config setting where practical):
- <a id="d19a1"></a>**D19a.1 Purposes**, in build order: (1) display; (2) marks for option holdings when quotes fail; (3) signals (skew, term, IV rank); (4) feeding the price-density view; (5) portfolio risk and scenarios.
- <a id="d19a2"></a>**D19a.2 Fit:**
  - SVI per expiry with no-butterfly and no-calendar-arbitrage constraints; SSVI is acceptable.
  - Raw quote IVs are overlaid.
  - The existing raw-interpolation view is kept as a fallback.
- <a id="d19a3"></a>**D19a.3 Coordinates:** fit in log-forward-moneyness against time. Display in % moneyness or delta.
- <a id="d19a4"></a>**D19a.4 Granular inputs**, per expiry and per contract, never one flat input:
  - **Forward:** from put-call parity on the near-ATM strike pairs, with a robust fit. Store the forward, the strikes used and the residual.
  - **Rates:** the Treasury curve interpolated to each expiry's exact year fraction, with the curve date recorded.
  - **Dividends:** a discrete projected cash-dividend schedule with ex-dates, built from history and announcements and fed to the CRR tree. Also show the dividend each forward implies, and flag gaps between the two.
  - **Borrow:** the parity-implied carry left after rates and dividends. Show it, and flag hard-to-borrow names.
  - **American quotes:** de-Americanised per contract with CRR and the discrete dividends to a European-equivalent IV before fitting. Show the early-exercise premium.
  - **Provenance:** each input shows its source and timestamp.
- <a id="d19a5"></a>**D19a.5 Stored grid:**
  - Daily, for holdings, watchlist, SPY and QQQ.
  - Expiries 1W, 1M, 2M, 3M, 6M and 1Y, crossed with deltas 10P, 25P, 50, 25C and 10C, plus the fit parameters.
- <a id="d19a6"></a>**D19a.6 Derived metrics:**
  - ATM term structure;
  - 25D risk reversal and butterfly;
  - IV rank and percentile (marked "warming up" until 1Y of history exists);
  - IV versus HV;
  - expected move per expiry;
  - price density per expiry from the fitted surface.
- *Rationale:* a flat rate, a flat dividend yield and an un-de-Americanised IV, as used today, bias the skew and the forwards.

### Automation and outputs

<a id="d20"></a>
**D20. Schedule.**

Times are America/Toronto and configurable; see [O2](#o2).
- Prices and FX daily after the close.
- Filings checked daily, with affected names revalued when something new arrives.
- Holdings and watchlist revalued and signals rescored nightly.
- Option chains snapshotted daily.
- Forex pulled every 15 minutes while FX is open (the existing schedule).
- Database backed up nightly.

<a id="d21"></a>
**D21. Outputs.**
- Outputs go to the dashboard only at first.
- Later milestones add threshold alerts, TP and SL hit warnings (warnings when a level is crossed, not execution), holding warnings, and a daily digest with headlines.
- Outbound notifications ship disabled behind a flag. There is no email or push during development.

### AI

<a id="d22"></a>
**D22. MCP-based AI framework.**
- **(a) MCP server inside the platform.** Read tools cover portfolio, valuations, signals, filings and jobs. Proposal tools write drafts only. It is usable from Claude Desktop.
- **(b) AI runner the scheduler can call.**
  - It starts headless Claude Code (`claude -p`) on Haiku 5.5 (`claude-haiku-5-5`) at low effort, with the platform MCP server attached.
  - It uses Adrian's Claude Pro login, not the API. Plan usage and flags must be verified before building.
- AI writes narratives and proposals only. It never produces authoritative numbers, and never changes holdings or trades without Adrian approving a draft.
- An API-key provider adapter exists behind the same interface but is disabled.
- Limits are plan usage caps, a single user, and a machine signed in to Claude Code.
- Details are in [07-ai-framework.md](07-ai-framework.md).

### Process

<a id="d23"></a>
**D23. Migration keeps full git history.**
- Each source repo is imported with `git subtree add`, or with `git filter-repo` plus a merge.
- Absorbed repos are archived only after their content is in main, and are never deleted. They are options-pricing-model, dcf-core, nd-polytope-visualizer, equity-research-platform and forex-research.
- equityvaluationengine and equity-reserach-platform are also archived.

<a id="d24"></a>
**D24. Test gates on every PR.** See [08-testing-and-ci.md](08-testing-and-ci.md).
- pytest per package plus ruff.
- erp_engine golden values unchanged unless `version.py` is bumped.
- dcf_core and erp_engine agree on shared end-of-period cases.
- forex causality, no-lookahead and ledger tests.
- Portfolio P&L reconciliation.
- Frontend type-check, lint and unit tests.

<a id="d25"></a>
**D25. Agents.**
- Agents commit and push on their branches and open PRs.
- Merging to `main` stays with Adrian unless he says otherwise.

### Decided from open items (2026-12-06)

Adrian answered these on their issues. Each one accepts the proposed default.

<a id="d26"></a>
**D26. Job queue is procrastinate on Postgres** (was [O4](#o4); decided on #136). procrastinate runs the jobs, keeps their history and runs the schedule through its periodic tasks.

<a id="d27"></a>
**D27. GIS page code is `GEO`, with `GIS` as an alias** (was [O7](#o7); decided on #133). Both codes open the same page.

<a id="d28"></a>
**D28. The AI runner runs on the host as a user process** (was [O18](#o18); decided on #155). Containers never get Claude credentials mounted.

<a id="d29"></a>
**D29. The `anthropic` Python SDK is an approved dependency** (extends [O15](#o15); decided on #157). It is used only by the disabled API adapter. Enabling the adapter or adding a key still needs Adrian.

### Decided from open items (2026-12-07)

Adrian answered these on their issues after the options sheet on #206 ([comment](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/206#issuecomment-7468048775)).

<a id="d30"></a>
**D30. Domain interfaces return `Result` with typed records** (decided on #205, option A). Every domain method in `platform_data/interfaces.py` returns `Result[Sequence[T], ProviderError]`. Each domain has its own record type (`Observation` for numeric series, `Headline`, `FigiMapping`, `CotRow`, ...). One PR updates the interfaces and every adapter.

<a id="d31"></a>
**D31. Realised P&L uses average cost** (was [O1](#o1); decided on #99, option B). This matches Canada's adjusted cost base. Lots are still stored one row per opening trade ([R5 on #206](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/206)), so the lot detail is kept, but realised P&L and cost basis come from the average-cost method. FIFO is not used. No migration of history is needed, because portfolio v2 already uses average cost.

<a id="d32"></a>
**D32. yfinance stays, with the terms risk accepted** (decided on #74, option 1). Yahoo's ToS §2(d)(ix)/(x) forbid automated collection. Adrian accepts the risk for personal, low-volume use. The adapter is throttled and cached, and its data is labelled unofficial and delayed. The Yahoo Finance RSS feed in the news adapter stays.

<a id="d33"></a>
**D33. Belief draws call the Decimal engine, with tracing off** (was [O12](#o12); decided on #60, options 1 and 4). geometry values every draw with `erp_engine` through the `Valuator` interface. `run_valuation(..., trace=False)` skips building the trace and hash for draws. The engine has no float fast path.

<a id="d34"></a>
**D34. The quote spread limit is 0.25** (was [O11](#o11); decided on #59). `MAX_RELATIVE_SPREAD = 0.25` everywhere. `vol_diagnostic` and METHODOLOGY are brought into line with it.

<a id="d35"></a>
**D35. SURF has the mockup's eight sub-tabs** (was [O6](#o6); decided on #125): `3.1` Vol Table, `3.2` 3D Surface, `3.3` Smile, `3.4` Term, `3.5` Skew, `3.6` Forwards, `3.7` Dividends, `3.8` Prices.

<a id="d36"></a>
**D36. 13F holdings come from the SEC quarterly Form 13F data sets** (decided on #84, option 1). The job downloads each quarter's data set and keeps only rows for CUSIPs in the universe. CUSIPs are entered by hand in `ref.instrument_identifiers` (source=manual), or read from the issuer's filings where stated. *Hand entry was not answered, so the default applies.*

<a id="d37"></a>
**D37. Polymarket is kept for personal, read-only use** (decided on #88, option 2). Adrian keeps the adapter despite the ToS: the §1/§4.1 restricted provinces and the §4.2 ban on data extraction. Public reads only, no trading, no redistribution.

#### Defaults applied (not answered; the options sheet said a skipped item takes the recommendation)

Adrian can override any of these on its issue.

<a id="d38"></a>
**D38. FINRA short interest is shown as unavailable** (#86, option 1).

<a id="d39"></a>
**D39. VIX comes from FRED (VIXCLS), and VIX3M-type series too where FRED has them.** VIX9D, VIX6M and SKEW are shown as unavailable. No Cboe adapter is built (#90, option 1).

<a id="d40"></a>
**D40. An agent completes the Kalshi terms check** (#203, option 1). It reads the Developer Agreement and Kalshi's rules for Canada. The adapter is kept if they allow read-only personal use and removed if not.

<a id="d41"></a>
**D41. WIRP shows the Atlanta Fed tracker by its own 3-month windows, labelled as such** (#204, option 1). Per-meeting probabilities come from the prediction-market sources only.

<a id="d42"></a>
**D42. Company locations are the SEC headquarters address plus extra locations entered by hand** (was [O5](#o5); #111, option A).

<a id="d43"></a>
**D43. `zstandard` is approved, and zstd becomes the raw archive's default codec** (extends [O15](#o15); #174, option A). Payloads already archived with gzip stay readable.

<a id="d44"></a>
**D44. `hypothesis` and `mpmath` are approved as test-only extras of `platform-engine`** (extends [O15](#o15); #176, option A).

<a id="d45"></a>
**D45. The AI runner may use the plan login (`claude -p`) for Adrian's own single-user use** (#155, option A). The API adapter (D29) stays disabled.

<a id="d46"></a>
**D46. forex-research import:** push local commit `4ce0a52` to a branch, merge it into the remote `main` (normal merge, no rewrite), then import the merged `main` (#48, option 1).

### Decided from frontend open questions (2026-12-07)

Adrian answered FQ1 to FQ7 on 2026-12-07 with the recommended option on each. FQ8 was already decided as D35.

<a id="d47"></a>
**D47. Frontend choices** (FQ1 to FQ7 in [frontend/open-questions.md](frontend/open-questions.md)):
- **FQ1:** no router or data-grid library (O17 approved as proposed).
- **FQ2:** Apache ECharts with echarts-gl, loaded lazily (echarts-gl only on SURF 3.2).
- **FQ3:** self-host Roboto Mono (400, 500 and 700, Latin subset, woff2 under `app/web/public/fonts/`).
- **FQ4:** 1280 px is the desktop minimum, designed at 1440×900. Below about 960 px the panels stack in one column. No phone layouts.
- **FQ5:** dev-only test and lint packages approved: `@playwright/test`, `@axe-core/playwright`, `@ladle/react`, `jsdom`, `@testing-library/react`, and `@typescript-eslint/*` with `eslint-plugin-react-hooks`. None ships in the production bundle. This unblocks #211, #212 and #213.
- **FQ6:** no virtualisation library. Tables show the first 500 rows, with `MORE` to add 500 more.
- **FQ7:** `95` exports the current page's tables as CSV (decimal strings, unformatted, with `source` and `as_of` columns). `96` and `SET` open a Settings page with the write token (set or not set only), the display time zone (America/Toronto, read only), and the build and API versions.

**D48. Non-USD listings are booked at face value as USD in the portfolio migration** (#113, owner decision 2026-12-07). Trades BBD.B (T030) and RY (T048) are CAD listings with no sell. The live ledger already treats untagged fills as USD (#24), so the migration does the same and lists them as `usd_treated_trades` in its report. No FX rate is invented. Converting them at the CAD/USD rate on the trade date would change NAV and needs a new decision.

**D49. `croniter` is an approved runtime dependency of the worker** (extends [O15](#o15); #299, option A). It parses the cron expressions of the scheduled jobs in `app/worker/jobs.py`. It is pinned in `app/worker/requirements.txt`.

**D50. FQ9 old-UI features, at the recommended options** (FQ9 in [frontend/open-questions.md](frontend/open-questions.md); approved by Adrian 2026-12-07, "deliver the fqs and os for me"). (a) `MKT` is a global code for the market overview (indices, movers, sector table), issue #225. (b) PORT has function tabs `1) Holdings`, `2) Stats`, `3) History`, `4) Checks`, and the group pie is a table, issue #226. (c) `<TICKER> DCF` is a security code, not a numbered tab. It shows the engine inputs as an editable form, and results come from the API calculator (an open POST). Nothing is stored, issue #227. Forex paper trading, replay and backtest stay dropped under D11 and O8.

**D51. scikit-learn is approved for the forex walk-forward research** (extends [O15](#o15); Adrian's choice on the #96 decision card, 2026-12-07). `forex.research.meters` uses `sklearn.linear_model.LogisticRegression`, and walk-forward depends on it. The forex package is `packages/forex` (#96). It is research-only and never books P&L (D11). Pinned to scikit-learn 1.9.1, the version in the frozen forex-research venv (#362).

**D52. TP and SL are paper levels inside the terminal (owner, 2026-12-11).** A take-profit or stop-loss level is stored on a trade. When a stored price crosses the level, the terminal closes the paper position at the level and writes an integrity-log row, so the portfolio changes. No broker linkage and no outbound order is ever sent. This supersedes the "warnings, not execution" line of the M5 scope above. D5 and D21 still apply to brokers and outbound orders. Outbound notification stays off by default.

### Decided from open items (2026-12-08)

Adrian answered these in the issue comments on 2026-12-08 and accepted #203 and #206 on the same date.

**D52. Kalshi kept with accepted risk** (#203, option 1). The D40 terms check found that Kalshi Developer Agreement v1.1 §3.1 prohibits storing or caching API data except to trade on Kalshi. Adrian accepts that breach for personal, low-volume, read-only use, with caching throttled and the data labelled. The adapter in `packages/data` stays unchanged, and its docstring records the verdict and the decision. Re-check before wider use.

**D53. Revenue and fade belief ranges recalibrated; EBIT and cash flow unchanged** (#277, option 1). Held-out 80% coverage was 64.9%, short mainly on revenue at horizons 2–3 ([band-coverage study](../research/band-coverage.md)). Only the revenue growth and fade ranges change. Acceptance: held-out coverage within the CI of 80%. Work in #360.

**D54. `tv_share` reported only for meaningful draws** (#281, option 1). `tv_share` is reported only where EV > 0 and explicit-period PV ≥ 0. Other draws are marked `not_meaningful`, and their share is shown. Engine numbers are unchanged. Work in #361.

**D55. Rich/Cheap rule for the vol screener and SURF** (Adrian, 2026-12-08, option 1). A name is Rich at IV rank 70 or more and Cheap at 30 or less, else Fair, once it has 252 days of stored IV history. Until then the label comes from IV30 over HV20: Rich at 1.20 or more, Cheap at 0.90 or less, else Fair. With neither input stored the label is unavailable. The rule lives in `_rich_cheap` in `app/api/routers/surface.py`.

**D56. Standing approval for merges, pushes and the final deploy** (Adrian, 2026-12-12). Adrian approves, in advance, merging green pull requests, agent pushes to branches, and the final deploy to the homeserver. He is asleep during these runs and cannot answer decisions, so agents act without waiting. Rules that still hold: merge only when every check is green and none is ignored; never merge with CI ignored; never force-push or rewrite published history; never change the Cloudflare route; never open a service publicly. Agents report each merge, push and deploy in the morning report, and Adrian reviews afterwards and says if anything needs changing. The approval covers pull requests in this repo only.

The #206 review outcome (R1–R24) is recorded on [#206](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/206); its changes are in #363–#366.

### Rules carried over from equity-research-platform (binding)

- Python for all authoritative financial calculations, with exact Decimal in the engine. The browser does no financial calculations (ERP D25).
- No Excel formula engine.
- Never fabricate financial data or sources. Every input keeps its source and timestamp.
- Server protection: do not touch unrelated Docker containers, the Cloudflare Tunnel, Tailscale, the firewall or system config without approval. No sudo. Do not expose internal services.
- Never commit `.env` files or secrets.
- **Superseded for this platform:** ERP's bans on "portfolio management" (MASTER_BRIEF lines 38, 409 and 1873) and on "AI functionality" (MASTER_BRIEF §15.5 and §20, CLAUDE.md). D2 and D22 supersede them. They still apply inside the archived ERP repository as a historical record.
- ERP's rule against adding dependencies without approval carries over. The approved set is in [O15](#o15).

## Proposed / open

These are assumptions. Each one is marked **Proposed** with the default the spec uses. Issues that depend on an item are labelled `needs-decision` until Adrian answers. When he answers, move the item into the approved list with a new D-number and date, and relabel the issues `agent-ready`.

<a id="o1"></a>
**O1. Lot method.** **Decided: [D31](#d31).**
- **Proposed:** FIFO tax lots, plus an average-cost view per position (US-style, since the base is USD). Specific-lot selection is allowed later through an optional `close_lot_id` on a sell.
- **Note:** today's portfolio v2 uses average cost (`run_ledger`), so the migration recomputes lots under FIFO and reports the difference.

<a id="o2"></a>
**O2. Exact job times (America/Toronto).** Proposed:

| Job | Time |
|---|---|
| Prices and FX | 17:30 Mon–Fri |
| Filings check | 06:30 daily |
| Revalue and rescore | 01:30 daily |
| Option chain snapshot | 16:45 Mon–Fri, after the 16:00 equity close. OPM snapshots at 21:30 UTC today |
| Forex pull | :06, :21, :36 and :51 while FX is open (unchanged) |
| Forex daily repair | 02:37 |
| Forex weekly | Sunday 04:13 |
| Database backup | 03:15 |

<a id="o3"></a>
**O3. Chart library.**
- **Proposed:** Apache ECharts plus echarts-gl. It covers time series, curves, heatmaps and the 3D surface D19a needs.
- uPlot is lighter but has no 3D.
- The design-system issue confirms this choice in its PR.
- See also [frontend/open-questions.md](frontend/open-questions.md#fq2).

<a id="o4"></a>
**O4. Job queue.** **Decided: [D26](#d26).**
- procrastinate on Postgres (ERP D2, D40, D41 precedent; durable; job history in the database) or APScheduler (simpler, in-process).
- **Proposed:** procrastinate for jobs and their history, with its periodic tasks for the schedule.

<a id="o5"></a>
**O5. Company locations for GIS.** **Decided: [D42](#d42).**
- **Proposed:** the headquarters address from SEC filings (submissions `addresses.business`), plus manual extra locations per instrument.
- Adrian has not decided.

<a id="o6"></a>
**O6. SURF sub-tab numbering.** **Decided: [D35](#d35).**
- The approved seed ([design/README.md](design/README.md) and the mockup) has eight sub-tabs: `3.1` Vol Table, `3.2` 3D Surface, `3.3` Smile, `3.4` Term, `3.5` Skew, `3.6` Forwards, `3.7` Dividends, `3.8` Prices.
- The planning prompt's D19a lists six (`3.3` Term, …, `3.6` Prices).
- **Proposed:** the seed's eight, because it is the approved design file and it gives Forwards its own tab, which D19a.4 needs.
- See also [frontend/open-questions.md](frontend/open-questions.md#fq8).

<a id="o7"></a>
**O7. GIS page code.** **Decided: [D27](#d27).**
- D7b says `GEO`; the seed and mockup say `GIS`.
- **Proposed:** register `GEO` as the code with `GIS` as an alias, so both work.

<a id="o8"></a>
**O8. Uncommitted local work.**
- `~/forex-research` has uncommitted changes to `app/main.py`, `app/static/*` and `fxdata/{cli,dukascopy}.py`, plus untracked paper-trading, replay and backtest code (`practice/`, `paper.js`, `replay.js`, `markup.js`). The paper-trading part conflicts with that repo's no-execution rule and with D11.
- `~/bbt-wt-alias` holds the uncommitted working-capital terminal-year fix for the classic DCF.
- **Proposed:**
  - Import only what is committed on the remote.
  - The classic-DCF rebuild issue re-implements the working-capital fix on the engine.
  - Adrian decides whether `practice/` is committed to a side branch, kept locally or discarded. The research suite will not book P&L either way.

<a id="o9"></a>
**O9. ERP import source.**
- **Proposed:** import `m2-ingestion` (6a38f12), which is a superset of `main`. It brings SEC ingestion, 18 Alembic migrations, procrastinate, the full workflow UI and the M3 valuation work, which is unreviewed and unmerged in its own repo.
- The alternative is to import `main` and cherry-pick ingestion later.

<a id="o10"></a>
**O10. Postgres version.**
- **Proposed:** Postgres 17 (as ERP uses).
- GIS stays on its own PostGIS 16.

<a id="o11"></a>
**O11. Quote spread limit.** **Decided: [D34](#d34).**
- `options_platform/data/quotes.py` uses `MAX_RELATIVE_SPREAD = 0.25`. METHODOLOGY §2 says 50%. `analytics/vol_diagnostic.py` uses 0.5.
- **Proposed:** 0.25 everywhere, the code value, and fix the docs.

<a id="o12"></a>
**O12. Engine speed inside belief draws.** **Decided: [D33](#d33).**
- `nd_geometry` evaluates the DCF once per Monte Carlo draw. Decimal `erp_engine` may be too slow for this.
- **Proposed:** benchmark first. If it is too slow, allow a float fast path inside `packages/engine` (same formulas, same code owner, tested against the Decimal path to a stated tolerance) rather than keeping a second DCF in geometry.
- This touches D8, so Adrian decides.

<a id="o13"></a>
**O13. Packages beyond D12.** Proposed additions:
- `packages/data`: provider interfaces, provenance and adapters, shared by the API and the worker.
- `packages/geo`: the GIS client named in D7b.
- `packages/dcf-oracle`: dcf_core as a test-only dependency.

<a id="o14"></a>
**O14. Platform port and tunnel.**
- **Proposed:** the platform API keeps serving on `:8080`, so the existing Cloudflare route `terminal.delicsouza.com → :8080` needs no change.
- forex (`:8090`) and options (`:5002`) are retired after parity. Any tunnel change needs Adrian's approval.

<a id="o15"></a>
**O15. Approved dependency set.**
- **Python:** fastapi, uvicorn, pydantic, sqlalchemy, alembic, psycopg, httpx, procrastinate (O4), yfinance, numpy, scipy, pandas, pyarrow (forex Parquet), plotly (existing geometry), mcp (Python MCP SDK, M6), anthropic (disabled API adapter, [D29](#d29)), zstandard ([D43](#d43)), ruff, pytest, import-linter; test-only: hypothesis and mpmath ([D44](#d44)); scikit-learn ([D51](#d51), also the portfolio regime clustering); hmmlearn (portfolio regime HMM, approved by Adrian 2026-12-18 on the Sharpe optimiser spec).
- **Frontend:** react, react-dom, typescript, vite, vitest, eslint, @tanstack/react-query, echarts and echarts-gl (O3), maplibre-gl (GEO).
- Anything else gets `needs-decision`.

<a id="o16"></a>
**O16. Cloudflare Access JWT verification.**
- `backend/auth.py` trusts `Cf-Access-Jwt-Assertion` by header presence alone when `TERMINAL_TRUST_CF_ACCESS=1`.
- **Proposed:** verify the JWT against the team's certs. This needs the Access team domain and AUD tag, which go in env.

<a id="o17"></a>
**O17. Frontend router and data grid.**
- **Proposed:** no router library. The code registry plus a small URL-sync hook is the router.
- Use plain tables, without a data-grid library, until a page needs one.
- See also [frontend/open-questions.md](frontend/open-questions.md#fq1).

<a id="o18"></a>
**O18. AI runner placement.** **Decided: [D28](#d28).**
- **Proposed:** the runner runs on the host as a user process (a systemd user service or a host-side worker), where the Claude Code login already lives.
- Containers never get credentials mounted. See [07-ai-framework.md](07-ai-framework.md#authentication-and-placement).

## Corrections from the code

The planning prompt (`CLAUDE_CODE_PROMPT.md` §0–§1) stated these facts. The repositories say otherwise. Checked on 2026-12-06.

| # | Prompt said | Code says |
|---|---|---|
| C1 | The terminal has SQLite portfolio v2; migrate SQLite to Postgres | Portfolio v2 is the JSON file `data/portfolio_v2.json` (88 trades, average cost, USD and CAD only, with per-trade `fx_usd`). SQLite `data/terminal.db` holds an unused legacy `portfolio` table, `alerts`, `price_cache` and `macro_cache`. Signals are JSON files (`data/signals_*.json`). The migration is JSON plus SQLite alerts to Postgres |
| C2 | The vendored `dcf_core` is an older copy | It is byte-identical to dcf-core branch `v2` (808de5b). main is v0.2.0, which adds WACC, sensitivity and optional mid-year. Both use float |
| C3 | Vendored `nd_geometry` | It is nd-polytope-visualizer `phase-29-scalable-polytope` (170f700) plus terminal-only edits to `dcf.py`, `filings.py` and `company.py`. The vendor README credits "n-dimm-sens", which is an empty repo. No copy has a version marker |
| C4 | options-pricing-model has its own copy of `nd_geometry` | It does, and it has diverged both ways. OPM's copy is the most hardened (shared IV solver, `checked_mid`, wing cap, calibration, WACC feasibility check #10), but it lacks phase-29's `input_overrides` and several modules |
| C5 | Stub packages `analytics`, `backtesting`, `flow`, `portfolio`, `risk`, `strategies` are empty | Only `backtesting`, `flow`, `portfolio` and `risk` are empty. `analytics` (implied_price, smile, smile_density, vol_diagnostic) and `strategies` (builders, payoff) have code |
| C6 | Carry forward options-pricing-model #8, #17, #41, #42, #43 | #8, #17, #42 and #43 are closed (resolved 2026-12-06). The open issues are #41 (belief direction count, hull volume) and #51 (belief bands under-cover out of sample) |
| C7 | equity-research-platform Postgres; dev and prod profiles | Postgres 17 (`postgres:17-alpine`). Dev and prod use overlay files (`compose.dev.yaml`, `compose.prod.yaml`) and separate project names, not Compose profiles |
| C8 | SEC ingestion is on unmerged `m2-ingestion` | True, but that branch is 54 commits ahead of main and also carries auth, the API, 18 migrations, the full UI and the M3 valuation work (D59–D63) |
| C9 | The terminal's working-capital gap | No commits exist. Branch `feature/fcf-working-capital` equals main. The fix (terminal-year FCF carries year N's working-capital change forever) is uncommitted in a local worktree, and no issue tracks it. Explicit years already subtract `nwc% × ΔRevenue` |
| C10 | The terminal has a Cloudflare tunnel | The config is outside the repo (`/etc/cloudflared/config.yml`, `terminal.delicsouza.com → :8080`). Cloudflare Access trust checks only that the header is present, not the JWT |
| C11 | The engine audit compares three engines | `polytope_model` (nd_geometry, mid-year) is the baseline, `erp_engine` (Decimal, mid-period) and `dcf_core` (float, end-of-period) are compared against it. The classic DCF in `backend/main.py` uses none of them |
| C12 | GIS has about 88 indicators | The indicator registry (`backend/src/geoint/indicators.py`) has about 263 on main (265 on a feature branch). The 88 comes from a stale ARCHITECTURE.md. GIS has no auth and listens on `:8000` by default |
| C13 | forex-research | It was shelved in its last commit, has no pyproject, and its app listens on `0.0.0.0:8090`, which clashes with ERP's prod port. Its systemd user units live outside the repo. The 14/20 pass bar has never been evaluated: the ledger holds six single-run MC stages, and the EMA/SMA `stage1` config was never frozen |
| C14 | FRED series used today | Keyless CSV: FEDFUNDS, CPIAUCSL, UNRATE, A191RL1Q225SBEA, DGS2, T10Y2Y, PCEPILFE, T10YIE, PAYEMS, ICSA, INDPRO, UMCSENT, VIXCLS, BAMLH0A0HYM2, DTWEXBGS, DCOILWTICO, M2SL, RSXFS, plus DGS10 (with ^TNX as fallback). BoC Valet V39079 |
| C15 | Option rates and dividends | Today both are flat: r is the latest ^IRX close (default 0.04), and q is a trailing-12-month dividend yield. There is no SVI. Quote spread limits disagree (O11). Two extra IV solvers remain: `vol_diagnostic.py`, and the vendored `option_combine` bisection |
| C16 | PR #40 is a draft | It was already marked ready for review |
