# 00 Overview

## Purpose

The goal is one private investment platform for Adrian, built inside this repository (`bloomberg-terminal`). It absorbs the useful parts of the other finance repositories:

| Repository | What comes in |
|---|---|
| `equity-research-platform` | `erp_engine`, the Decimal valuation engine with golden tests and an independent reference. Also its SEC ingestion, Compose and Postgres patterns, and React shell |
| `options-pricing-model` | `options_platform`: BSM, CRR, IV, smile, quote-acceptance rule, calibration. Also its hardened copy of `nd_geometry` |
| `nd-polytope-visualizer` | The upstream of `nd_geometry`: belief distributions, polytopes and the combined view |
| `dcf-core` | A small float DCF kernel, kept only as a test oracle |
| `forex-research` | `fxdata` (Dukascopy to a 15m Parquet store) and `research` (the pre-registered walk-forward harness and ledger) |

`geospatial-intelligence` stays a separate service that the platform calls over HTTP ([D7b](01-decisions.md#d7b)). `equityvaluationengine` and `equity-reserach-platform` are archived without import.

Everything is organised around the portfolio: holdings, trades and P&L ([D2](01-decisions.md#d2)). Valuation, options, geometry, signals, forex, rates, economics and risk all read the portfolio and the watchlist, and report back into it.

## Users

There is one user, Adrian. The platform is private ([D1](01-decisions.md#d1)). It runs on the homeserver, and is reached over the LAN, Tailscale, or the existing Cloudflare tunnel with Access.

## Scope

In scope:

- **Portfolio.** Manual trade entry for stocks, ETFs, options, bonds, FX and cash. Lots, positions, cash ledger and P&L, multi-currency with base USD.
- **Valuation.** One authoritative engine (`erp_engine`), belief distributions and geometry, the engine audit, and confluence signals.
- **Options.** Chains, model versus market, IV, Greeks, the vol surface, and option marks.
- **Bonds.** Priced from FRED and Treasury curves.
- **Rates, economics and prediction markets.** The `RATES`, `ECO`, `WIRP` and `PRED` pages.
- **Fundamentals.** Fundamentals from SEC filings, 13F ownership, Form 4 insiders and short interest (`FA`).
- **Forex.** The forex research suite, with its research rules unchanged.
- **Jobs.** A scheduler and worker with job history and a health page.
- **Alerts and digest.** Threshold alerts, TP and SL warnings, holding warnings and a daily digest. Sending is disabled by default.
- **AI.** An MCP server and a headless Claude runner that writes drafts only.
- **Frontend.** A React and TypeScript terminal UI with command-line navigation.

## Non-goals

- **No broker execution or broker import.** TP and SL are paper levels inside the terminal that modify the portfolio, with no broker linkage ([D52](01-decisions.md#d52); D5 and D21 for the broker rule).
- **No trading on prediction markets.** Kalshi and Polymarket are read only.
- **No paid data.** Adding one needs Adrian's approval ([D7](01-decisions.md#d7)).
- **No Excel formula engine.**
- **No faked data.** Options flow, real-time quotes and full historical option chains are shown as unavailable.
- **No AI-produced authoritative numbers.** AI never changes holdings or trades without an approved draft ([D22](01-decisions.md#d22)).
- **No merge of the GIS repository, database or Compose file.**
- **No public multi-user product.** Native-binary distribution is an investigation only ([D13](01-decisions.md#d13)).

## Spec map

| File | Content |
|---|---|
| [01-decisions.md](01-decisions.md) | Approved decisions D1–D29, open items, corrections |
| [02-architecture.md](02-architecture.md) | Layout, packages, processes, security |
| [03-data-model.md](03-data-model.md) | Postgres entities, Parquet store |
| [04-engines-and-analytics.md](04-engines-and-analytics.md) | Valuation, options, surface, bonds, portfolio analytics |
| [05-data-sources-and-jobs.md](05-data-sources-and-jobs.md) | Providers, schedule, data quality |
| [06-frontend.md](06-frontend.md) | Terminal UI, codes, pages |
| [07-ai-framework.md](07-ai-framework.md) | MCP server, runner, drafts |
| [08-testing-and-ci.md](08-testing-and-ci.md) | Gates, fixtures, golden files |
| [09-migration-plan.md](09-migration-plan.md) | History-preserving imports, cutover, archive |
| [10-milestones.md](10-milestones.md) | M0–M6, exit criteria, tracking issues |
| [data-sources.md](data-sources.md) | Approved source list (seed, source of truth) |
| [design/README.md](design/README.md) | Approved look and codes (seed, source of truth) |

## Glossary

| Term | Meaning |
|---|---|
| Base currency | USD. All reporting totals are in USD |
| Native currency | The currency an instrument trades or settles in. Every trade, lot and cash row keeps it |
| Lot | An open quantity from one buy (or sell-short) trade, with its cost in native currency and in USD |
| Position | Derived: the sum of open lots per account and instrument. It is never stored as the source of truth |
| Mark | The price used to value a position on a date, with its source (`quote`, `model`, `manual`) |
| Quote-acceptance rule | The shared test that decides whether an option bid/ask is usable (two-sided, not crossed, spread limit, mid at or above intrinsic). See [04](04-engines-and-analytics.md#quote-acceptance-rule) |
| Provider | An adapter for one external source, behind a common interface, returning values with provenance |
| Provenance | Source, retrieval time, and as-of date or vintage, stored with every value |
| Engine | `erp_engine`, the single authoritative valuation engine |
| Oracle | `dcf_core`, used only in tests to cross-check the engine on shared cases |
| Belief distribution | `nd_geometry`'s distribution of fair values from ranges of inputs |
| Surface | The fitted implied-volatility surface for one underlying and as-of time |
| Draft | An AI-written narrative or proposal waiting for Adrian's approval. It never changes data by itself |
| Code | A command-line mnemonic (`PORT`, `AAPL OPT`) registered in the code registry |
| Tracking issue | A per-milestone issue listing that milestone's issues in order |
