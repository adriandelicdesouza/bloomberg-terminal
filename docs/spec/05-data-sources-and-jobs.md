# 05 Data sources and jobs

[data-sources.md](data-sources.md) is the approved source list and stays the source of truth for which sources may be used. This file covers how they are used.

## Provider interface

All providers live in `packages/data` ([O13](01-decisions.md#o13)). Only `data`, `geo` and `forex.fxdata` make outbound HTTP calls ([02](02-architecture.md#package-boundaries-and-dependency-direction)).

```text
Provider
  id: str                       # "fred", "sec", "yfinance", "kalshi", ...
  terms_checked: date           # when an agent last verified terms and limits
  rate_limit: RateLimit         # requests per second / minute, enforced client-side
  fetch(request) -> Result[Payload, ProviderError]
Payload
  values: list[Observation]     # each with source, retrieved_at, as_of / vintage
  raw_ref: str | None           # archived raw response key (zstd, as ERP archive.py)
ProviderError
  kind: unavailable | rate_limited | terms | not_found | bad_data
```

Domain interfaces sit on top. Engines and pages call these and never call a provider directly. Every domain method returns `Result[Sequence[T], ProviderError]` ([D30](01-decisions.md#d30)): a failure is returned as `Err(ProviderError)` and is never raised, so a caller handles domain and `fetch` failures the same way. `T` is the typed record for that domain, defined in `platform_data/records.py` or `platform_data/provider.py`: `Observation` for numeric series, `Headline` for news text, `FigiMapping` for identifier mappings and `CotRow` for COT positioning. Protocols live in `platform_data/interfaces.py`, and each adapter class satisfies the Protocol it backs (checked in `tests/adapters/test_domain_protocols.py`).


| Interface | Methods | Backed by |
|---|---|---|
| `PriceSource` | `daily(instrument, start, end)`, `quote(instrument)` | yfinance |
| `ChainSource` | `expiries(underlying)`, `chain(underlying, expiry)` | yfinance |
| `FxRateSource` | `daily(base, quote, start, end)` | FRED H.10 series (DEXCAUS, DEXUSEU, …); yfinance as fallback |
| `CurveSource` | `curve(curve_id, date)` | FRED (DGS1MO … DGS30); Treasury Fiscal Data as primary for the par curve |
| `SeriesSource` (the `economics` layer, [D7a](01-decisions.md#d7a)) | `meta(series_id)`, `observations(series_id, start, end, vintage=None)` | FRED CSV or API, ALFRED, BLS, BEA, BoC Valet, StatCan, ECB, World Bank, IMF, EIA |

The facade (`platform_data/economics.py`, issue #77) routes `PREFIX:NATIVE` ids (`FRED:DGS10`, `BOC:V39079`) only when the id is registered in `econ.series`. The seed (migration 0008) is FRED C14 plus BoC V39079. Metadata in the seed is unverified against the source pages and is flagged in the notes column.
| `FilingsSource` | `submissions(cik)`, `companyfacts(cik)`, `frames(tag, unit, period)` | SEC EDGAR (ported from ERP `ingestion/sec*.py`) |
| `InsiderTxSource` | `insider_tx(instrument)` | SEC Form 4 |
| `OwnershipSource` | `holdings_13f(instrument)`, `short_interest(instrument)` | SEC 13F, FINRA |
| `PredictionSource` | `markets(filter)`, `prices(market_ids)` | Kalshi, Polymarket |
| `RateProbSource` | `fomc(meeting)` | Kalshi and Polymarket FOMC markets, Atlanta Fed MPT, NY Fed reference rates |
| `VolIndexSource` | `daily(index)` | Cboe |
| `FactorSource` | `factors(model, freq)` | Ken French library |
| `PositioningSource` | `cot(market)` | CFTC public API |
| `ReferenceDataSource` | `erp()`, `industry_betas()` | Damodaran datasets |
| `IdentifierSource` | `map(identifiers)` | OpenFIGI |
| `NewsSource` | `headlines(query, since)` | GDELT, existing RSS feeds (Yahoo, Google News) |

A paid provider later implements the same interface. Enabling it needs Adrian's approval ([D7](01-decisions.md#d7)).

## Per-source notes

Before building an adapter, the agent **verifies current terms, rate limits and endpoints**. It records them in the adapter module docstring and in `terms_checked`. If the terms forbid this use, it drops the source and says so in the issue.

The limits below are starting points to confirm, not verified facts.

| Source | Limits and terms to confirm | Fallback when down |
|---|---|---|
| yfinance | Unofficial and may break. Keep requests low (throttle about 1 req/s, cache). Not for redistribution | Last stored close, marked stale. Chains: the last snapshot. Option marks fall back to the model |
| SEC EDGAR | 10 req/s ceiling. Platform cap 5 req/s with a lock (ERP D45). User-Agent with contact required, from env (ERP D42) | Skip the job with a health error. Never fabricate a contact |
| FRED CSV | Keyless graph CSV, used today | FRED API |
| FRED API / ALFRED | Free key; documented request limits | CSV for current values (no vintages) |
| Treasury Fiscal Data | Public, no key | FRED DGS* series |
| NY Fed Markets API | Public | FRED EFFR and SOFR |
| BLS | v2 API with a free key raises the limits | Mark the series stale |
| BEA, EIA | Free key | Mark stale |
| BoC Valet, StatCan, ECB, World Bank, IMF | Public | Mark stale |
| Kalshi | Public market-data endpoints, no auth, cached a few seconds. Read only | Show the venue as unavailable on `WIRP` and `PRED` |
| Polymarket Gamma / CLOB | Public reads. Read only | As Kalshi |
| Atlanta Fed MPT | Daily published data. Check the download format and terms | Omit the cross-check column |
| Cboe | Not used: terms forbid storing Cboe content without a licence ([D39](01-decisions.md#d39)) | FRED VIXCLS (VIX) and VXVCLS (VIX3M); VIX9D, VIX6M and SKEW shown unavailable |
| CFTC COT | Public Socrata API | Mark stale |
| Ken French | Zip CSV downloads | Last stored |
| Damodaran | Annual spreadsheets. Check the terms for automated download | Last stored, with its date shown |
| OpenFIGI | Free key; small batch limits | Manual identifier entry |
| GDELT | Public; heavy rate limiting | RSS feeds |
| FINRA short interest | Public files. Check the format and terms | Mark unavailable |
| Dukascopy | Public bi5 downloads, used by forex today | No new bars; the research suite is unaffected |
| GIS (internal) | Own service ([D7b](01-decisions.md#d7b)) | "GIS unavailable" |

### Economics adapter status (issues #80 to #82, checked 2026-12-07)

| Source | Status | Reason |
|---|---|---|
| BLS (v2) | Built, `packages/data/.../adapters/bls.py` | Terms page has no use restriction; 500 queries/day with key |
| World Bank | Built, `adapters/intl.py` | Website terms, no key; no limit published (client limit 2 req/s) |
| EIA (v2) | Built, `adapters/eia.py` | Free key, reuse with attribution; limits unspecified (client limit 1 req/s) |
| BEA | Not built | Terms PDF unreadable in the check; limits only from a secondary source. Re-check before building |
| IMF | Not built | IMF terms prohibit bulk download by automated technology without permission |
| StatCan | Not built | Open licence verified; WDS endpoint and limits not confirmed in this check |
| ECB | Not built | Data Portal returned HTTP 503 during the check; reuse policy OK, endpoint and limits unconfirmed |

Not available free, and labelled so in the UI: options flow, real-time quotes, full historical option chains and CME FedWatch.

## Schedule ([D20](01-decisions.md#d20))

The worker owns every schedule. Times are America/Toronto and come from config. The proposed defaults are in [O2](01-decisions.md#o2).

| Job | Universe | What it does | Idempotency key |
|---|---|---|---|
| `prices_fx_daily` | holdings, watchlist, benchmarks, FX pairs | Daily bars and FX rates for the last N days (upsert) | `(job, trading_date)` |
| `filings_check` | US filers in the universe | SEC submissions diff. New filings ingest facts and enqueue `revalue` for affected names | `(job, date)`; facts by accession |
| `revalue_rescore` | universe | Engine runs, belief runs, audit, signal rescoring, NAV snapshot | `(job, date)`; a rerun replaces nothing and appends |
| `chain_snapshot` | universe with options, plus SPY and QQQ | Store chains, build surfaces, the grid and metrics | `(job, underlying, date)` |
| `forex_pull` | EUR/USD | Dukascopy pull every 15 minutes while FX is open. The daily repair and weekly jobs keep their current behaviour | `(job, hour_slot)` |
| `econ_refresh` | registered series | Observations with vintages | `(series, vintage)` |
| `pred_refresh` | registered markets | Kalshi and Polymarket prices, FOMC probabilities | `(market, ts bucket)` |
| `db_backup` | | `pg_dump` to the backup directory, keeping N copies. The forex Parquet backup is kept | `(job, date)` |
| `alerts_check` (M5) | rules | Evaluate thresholds, TP and SL, holding warnings | `(rule, date)` |
| `digest` (M5) | | Build the daily digest | `(job, date)` |

Rules for every job:

- **Idempotent.** A rerun with the same key does not duplicate rows. Upsert on natural keys; append-only tables use the key to skip.
- **Retries.** Exponential backoff with jitter: 3 tries for transient errors, none for `terms` or `bad_data`. A provider's rate limit is respected across jobs through one client per provider.
- **Backfill.** Each job accepts `--from` and `--to` and runs the same code path. Backfills are throttled below the live rate limits.
- **History.** Each run writes `jobs.runs` (status, counts, error, duration). `JOBS` shows schedule, last run, result and next run.
- **Missed runs.** After downtime, the scheduler runs a missed daily job once. It does not run every missed slot. forex gap repair stays as it is today.

### Saved routines (M4, #721)

A saved routine is a named, ordered list of registered jobs with its own cron in the
schedule file (`[routines.NAME]`, `steps = [...]`). Steps are job names, never shell
commands. Each step records its own run row, and the first failed step stops the routine.
The format is documented in `app/worker/README.md`. No AI runner is involved.

## Data-quality flags

Flags are stored per value or per run in `jobs.data_quality`. They are shown on the page next to the value, and are never hidden:

| Flag | Meaning |
|---|---|
| `stale` | Older than the expected frequency allows |
| `missing` | The source returned nothing |
| `non_us_filer` | No SEC data; manual input needed ([D7](01-decisions.md#d7)) |
| `quote_rejected` | Failed the quote-acceptance rule (reason attached) |
| `model_mark` | Valued by the model, not a quote |
| `extrapolated` | Surface region beyond the last listed expiry |
| `warming_up` | Not enough history (IV rank needs 1Y) |
| `fx_missing` | No FX rate for the date; the previous business day's rate is used and flagged |
| `conflict` | Two sources disagree beyond tolerance (ERP D13 pattern) |
| `venue_gap` | Kalshi and Polymarket FOMC probabilities differ by more than 5 points |
| `projected` | A projected dividend, not an announced one |
| `unofficial` | Value from an unofficial source (yfinance, [D32](01-decisions.md#d32)); may break and is not for redistribution |
| `delayed` | Quote or trade value that may lag the exchange (yfinance) |
