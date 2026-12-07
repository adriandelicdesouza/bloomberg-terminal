# 03 Data model

Postgres is the system of record ([D13](01-decisions.md#d13)). This file describes entities, not DDL. Alembic migrations are written per schema slice in M2.

## Conventions

- **Money and prices** are `NUMERIC` in the database and `Decimal` in Python (ERP D9). Floats appear only in analytics outputs that say so (for example surface fits).
- **Currency.** Every monetary column has a sibling `currency` (ISO 4217) column, or inherits it from its parent row. USD totals are computed, not stored as truth, except in snapshot and report tables that say so.
- **Provenance.** Every externally sourced value carries `source` (provider id), `retrieved_at` (UTC) and, where the source has one, `as_of` or `vintage`. Manual inputs use `source='manual'` and record who and when.
- **Time.** Timestamps are UTC `timestamptz`. Trading dates are `date` in the instrument's exchange calendar. FX and pricing dates are `date`.
- **Immutability.** Trades and cash rows are never edited in place. A correction is a reversing row plus a new row, linked by `corrects_id`. Valuations, signals and job runs are append-only.
- **Ids.** `bigint` identity keys internally. External identifiers live in `ref.instrument_identifiers`.

## Schemas and entities

### `ref`: reference data

| Entity | Key fields |
|---|---|
| `currencies` | code, name, minor units |
| `exchanges` | MIC, name, timezone, calendar id |
| `instruments` | id, `kind` (`equity`, `etf`, `option`, `bond`, `fx_pair`, `cash`), display symbol, name, native currency, exchange, active flag |
| `instrument_identifiers` | instrument, scheme (`ticker`, `cik`, `figi`, `isin`, `cusip`, `occ`, `yahoo`), value, valid from/to |
| `option_contracts` | instrument (kind=option), underlying instrument, right (C/P), strike, expiry, style (American/European), multiplier (default 100, tagged `convention`, OPM #43), deliverable |
| `bond_terms` | instrument (kind=bond), issuer, coupon rate, coupon frequency, day count, issue date, maturity, face, callable flag, credit spread (optional; used only when the D9 flag is on) |
| `fx_pairs` | instrument (kind=fx_pair), base currency, quote currency |
| `instrument_locations` | instrument, kind (`hq_sec`, `manual`), address, lat/lon, source ([O5](01-decisions.md#o5)) |

### `pf`: portfolio

| Entity | Key fields |
|---|---|
| `accounts` | id, name, base currency (USD), broker label (text only), active |
| `trades` | id, account, instrument, side (`buy`, `sell`, `sell_short`, `buy_to_cover`), quantity, price (native), currency, fees (native), trade date, settle date, `fx_to_usd` (rate used and its source), note, `corrects_id`, created_at |
| `lots` | id, account, instrument, opening trade, open quantity, cost per unit (native), cost per unit USD (at the open-date FX rate), opened_at, closed quantity. Maintained by the ledger ([O1](01-decisions.md#o1)) |
| `lot_closures` | closing trade, lot, quantity, realized P&L native, realized P&L USD |
| `cash_ledger` | id, account, currency, amount (signed), kind (`deposit`, `withdrawal`, `trade`, `fee`, `dividend`, `coupon`, `interest`, `fx_conversion`, `option_premium`, `expiry`, `assignment`), linked trade or corporate action, date, `fx_to_usd` (NULL = rate not recorded, for rows written before migration 0007; USD rows carry 1; new non-USD rows must carry a rate) |
| `corporate_actions` | instrument, kind (`split`, `cash_dividend`, `stock_dividend`, `merger`, `symbol_change`, `return_of_capital`), ex-date, pay date, ratio or amount, currency, `fx_to_usd` (required for non-USD `return_of_capital`), source |
| `option_events` | id, account, option instrument, kind (`expire`, `assign`, `exercise`), underlying and right (`call`, `put`) and strike (assign and exercise only), quantity in contracts, multiplier, currency, `fx_to_usd`, event date. Append-only (trigger, as for `trades`). Replayed by the loader as `Expire` or `Assign` ledger events; `trades` is not changed |
| `orders` | id, account, instrument, direction (`long`, `short`), linked lot or position, entered take-profit and stop-loss values, level basis (`price` or `pct_from_cost`), resolved `tp_price` and `sl_price` (absolute trigger prices), status (`active`, `tp_hit`, `sl_hit`, `cancelled`), last check. No execution: a hit raises a warning ([D21](01-decisions.md#d21)) |
| `targets` | allocation targets by group (class, currency, custom group). Carried from portfolio v2 `targets` and `groups` |
| `watchlist` | instrument, added_at, note, tags. Its union with holdings is the job universe ([D6](01-decisions.md#d6)) |

**Cash and corporate actions (#100, D31).** `packages/portfolio/src/portfolio/cash.py` and `ledger.py`. Trade cash includes fees (`trade`, or `option_premium` for options). Assignment books the strike leg (`assignment`); expiry books no cash. Cash dividends pay the holding at the ex-date, negative for a short (`dividend`). Stock dividends add shares and, with a declared value in `corporate_actions.amount`, add that value to cost; a short's cost is reduced. Manual rows (deposit, withdrawal, fee, coupon, interest, fx_conversion) are supplied by the caller. Reversals are append-only: a manual row with `corrects_id` cancels a manual row or a cash dividend, per account. **Return of capital (#261, D31).** `return_of_capital` is a per-share amount paid on the ex-date. For a long position it reduces the average cost basis (Canadian ACB). The part of the distribution above the remaining basis is a realised gain. The basis then floors at zero. The distribution is booked as cash (`dividend`). Native and USD basis are both reduced, and the USD excess uses the ROC-date rate. For a short position the ROC is cash only: the short owes the distribution and the proceeds basis is unchanged.

**Percentage levels (#261).** For `pct_from_cost`, `take_profit` and `stop_loss` hold percentages where 15 means +15%. They are resolved to absolute prices when the order is created and stored in `tp_price` and `sl_price`. Later trades do not move them. `pf.orders` has no lot-cost basis stored, so existing `pct_from_cost` rows cannot be migrated automatically.

**Positions are derived.** A position is the sum of open lots by account and instrument. A view or materialised view `pf.positions_v` exposes quantity, average cost, FIFO cost, last mark and its source, market value in native and USD, and unrealised P&L in native and USD.

**Daily snapshots.** `pf.nav_daily` records, per account and date, NAV in USD, cash per currency, and day and total P&L. It is written by the nightly job, so history never depends on today's prices.

### `market`: prices, rates, curves

| Entity | Key fields |
|---|---|
| `prices_daily` | instrument, date, open, high, low, close, adjusted close, volume, currency, source, retrieved_at |
| `quotes_snapshot` | instrument, ts, bid, ask, last, bid size, ask size, venue, source (used by the strips; never shown as real-time) |
| `fx_daily` | base, quote, date, rate, source (FRED H.10 or yfinance), retrieved_at. Every currency is converted to USD through this table ([D4](01-decisions.md#d4)) |
| `marks` | instrument, date, value, currency, method (`quote`, `model_bsm`, `model_crr`, `model_bond`, `manual`), quote-acceptance result, model inputs hash |
| `yield_curves` | curve id (`UST_PAR`, `UST_ZERO`), date, tenor (months), rate, source, vintage |
| `option_chain_snapshots` | underlying, snapshot ts, contract, bid, ask, last, volume, open interest, IV (vendor), `last_trade_time` (OPM #42), source |
| `vol_surfaces` | underlying, as-of ts, model (`svi`, `ssvi`, `raw_interp`), per-expiry params (JSON), arbitrage checks, inputs hash |
| `vol_surface_inputs` | surface, expiry, forward, strikes used, parity residual, rate and curve date, dividend schedule used, implied dividend, borrow, provenance |
| `vol_grid_daily` | underlying, date, tenor (1W–1Y), delta bucket (10P, 25P, 50, 25C, 10C), IV ([D19a.5](01-decisions.md#d19a5)) |
| `vol_metrics_daily` | underlying, date, IV30, IV90, HV20, IV rank, IV percentile (null while warming up), 25D RR, 25D fly, term ratio, expected move per expiry |

### `econ`: economic series

| Entity | Key fields |
|---|---|
| `series` | id (`FRED:DGS10`, `BLS:CUUR0000SA0`, …), source, title, frequency, units, seasonal adjustment, notes |
| `observations` | series, date, value, vintage (realtime start), retrieved_at |
| `pred_markets` | venue (`kalshi`, `polymarket`), market id, event, title, close time, linked code (`WIRP`, `ECO`, `RATES`, `FX`, `PORT`) |
| `pred_prices` | market, ts, yes price, volume, open interest, source |
| `fomc_probabilities` | meeting date, source (venue or `atlanta_fed_mpt`), P(cut), P(hold), P(hike), implied rate, ts |

### `source` and `fin`: filings and fundamentals

These are ported from ERP `m2-ingestion` (migrations 0003 onward) where they fit:

| Entity | Key fields |
|---|---|
| `source.providers`, `source.provider_fetches` | provider, URL, status, bytes, hash, ts (fetch audit) |
| `source.filings` | CIK, accession, form, filed date, period, URL |
| `source.reported_facts` | filing, taxonomy, tag, unit, period, value, decimals, dimension. Every `FA` cell links back to its filing and tag |
| `fin.holdings_13f` | filer, period, instrument, shares, value |
| `fin.insider_tx` | filer, instrument, transaction date, code, shares, price, ownership after (Form 4) |
| `fin.short_interest` | instrument, settlement date, short interest, days to cover (FINRA) |
| `fin.datasets` | standardised statement datasets (ERP D10/D11 first- versus latest-reported rules) |

### `val` and `sig`: valuations and signals

| Entity | Key fields |
|---|---|
| `val.runs` | instrument, run ts, engine version (`ENGINE_VERSION` plus `MODULE_VERSIONS`), input hash, inputs (JSON, each with source and timestamp), outputs (per-share value, EV, equity value, trace), trigger (`nightly`, `filing`, `manual`) |
| `val.belief_runs` | instrument, run ts, geometry version, engine version, draws, band percentiles, coverage note |
| `val.audit` | instrument, run ts, engine value, oracle value (where comparable), geometry median, gaps, pass or fail per threshold |
| `sig.scores` | instrument, run ts, family scores, combined score, verdict, inputs hash, scorer version |

### `jobs`

The queue tables belong to procrastinate if [O4](01-decisions.md#o4) is approved. They live in schema `jobs`, frozen SQL as ERP D41 does.

The platform's own tables:
- `jobs.definitions`: name, schedule, enabled, universe.
- `jobs.runs`: definition, started, finished, status, counts, error, log excerpt, parameters, idempotency key.
- `jobs.data_quality`: run, instrument, flag, detail.

### `notify`

| Entity | Key fields |
|---|---|
| `rules` | kind (`threshold`, `tp_sl`, `holding`), target, condition, enabled |
| `events` | rule, ts, payload, severity, acknowledged |
| `outbound` | event, channel, status (`suppressed` while `NOTIFY_OUTBOUND_ENABLED=0`), attempted_at |
| `digests` | date, body (Markdown), headlines used (with source and URL) |

### `ai`

| Entity | Key fields |
|---|---|
| `drafts` | id, kind (`narrative`, `trade_proposal`, `watchlist_change`, `order_level_change`), subject, body, structured proposal (JSON), model, provider (`claude_cli`, `api`), tool calls log, status (`draft`, `approved`, `rejected`, `applied`), created_at, decided_at |
| `runs` | runner invocation, prompt id, start and end, exit status, usage note |

### `auth` (minimal)

There is a single user. There are no sessions beyond the write-token model ([02](02-architecture.md#security-model)). `auth.audit_events` records every write: route, ts, client class (LAN, token, CF Access) and a summary.

## Forex Parquet store alongside Postgres

- Bars stay in Parquet ([D13](01-decisions.md#d13)):
  - `${FOREX_DATA_DIR}/m15/YYYY-MM.parquet`, monthly 15-minute EUR/USD;
  - `${FOREX_DATA_DIR}/raw/YYYY/MM/YYYY-MM-DD.bi5`, the raw Dukascopy day files.
- The worker writes them. The API reads them read-only.
- The research ledger stays an append-only JSONL file (`ledger/runs.jsonl`) under the package's data directory. It is never moved into Postgres, because the append-only file is part of the pre-registration rule.
- Postgres holds only an index of ledger records (`fx.research_runs`: stage, config hash, run, result, ts) for display on `FX`. The index is rebuilt from the file.
- Portfolio FX trades are ordinary `pf.trades` on `fx_pair` instruments, priced from `market.fx_daily`. They never touch the research store ([D11](01-decisions.md#d11)).
