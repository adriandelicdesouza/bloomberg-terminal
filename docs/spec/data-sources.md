# Data sources (approved 2026-12-06)

Free sources only, until Adrian approves a paid one.

Every source sits behind a provider interface. Every stored value keeps its source, retrieval time and, where the source has one, its as-of date or vintage.

Before building an adapter, check the source's current terms, rate limits and endpoints. Drop any source whose terms forbid this use, and say so in the issue. Never fabricate or backfill data that a source did not return.

| Area | Source | Access | Use |
|---|---|---|---|
| Prices, chains | yfinance | free, unofficial | Quotes, history, option chains. Our own daily snapshots build chain history |
| Fundamentals | SEC EDGAR XBRL companyfacts and frames | free; User-Agent contact required (env, never in code) | Statements, `FA` page, engine inputs (US filers) |
| Ownership | SEC 13F | free | Institutional ownership on `FA` |
| Insiders | SEC Form 4 | free | Insider transactions on `FA` |
| Short interest | FINRA | free | Short interest and days to cover |
| Macro | FRED (CSV, or API with a free key; ALFRED vintages) | free | ~20 series used today; full catalogue for `ECO` |
| Curves | FRED, US Treasury Fiscal Data | free | UST curve for `RATES`, bond pricing, option rates |
| Money markets | NY Fed Markets API (EFFR, SOFR) | free | `RATES`, `WIRP` |
| Rate probabilities | Kalshi and Polymarket FOMC markets; Atlanta Fed Market Probability Tracker (daily, SOFR options) as cross-check | free | `WIRP`. CME FedWatch API is paid, so it is excluded |
| Prediction markets | Kalshi public REST `https://external-api.kalshi.com/trade-api/v2` (markets, events, series, orderbook; no auth; cached a few seconds) | free | `PRED`, `WIRP`. Read only, no trading |
| Prediction markets | Polymarket Gamma `https://gamma-api.polymarket.com` (discovery), CLOB `https://clob.polymarket.com` (prices, books) | free, public reads | `PRED`, `WIRP`. Read only, no trading |
| Volatility indices | FRED `VIXCLS` (VIX) and `VXVCLS` (VIX3M) only. No Cboe adapter: Cboe terms forbid storing its data without written consent (D39, #90). VIX9D, VIX6M and SKEW are not on FRED, so they show as unavailable | free (FRED) | Market vol context |
| Positioning | CFTC Commitments of Traders (public API) | free | Futures positioning |
| Factors | Ken French data library | free | Factor exposures and attribution |
| Valuation inputs | Damodaran datasets (ERP, industry betas) | free | Engine defaults |
| Economics | BLS, BEA, Bank of Canada Valet, StatCan, ECB, World Bank, IMF, EIA (free key) | free | `ECO` |
| FX research | Dukascopy | free | Forex research bars (Parquet) |
| Identifiers | OpenFIGI (free key) | free | Symbol mapping |
| News | GDELT; existing RSS feeds | free | Headlines for the digest |
| **Not available free** | Options flow (sweeps and blocks), real-time quotes, full historical option chains, CME FedWatch | paid | Show as unavailable. Never fake them |

## Valuation accuracy harness (research, 2026-12-22)

Used only by `scripts/research/valuation_accuracy.py` (see `docs/research/valuation-accuracy/REPORT.md`).

| Use | Source | Terms status | Decision |
|---|---|---|---|
| Batch universe (tickers, CIK, SIC) | SEC `company_tickers_exchange.json` and `data.sec.gov/submissions` | Public domain; fair access 10 req/s; User-Agent with contact required, read from `SEC_USER_AGENT` | Used. Contact is never stored in code |
| Street price targets (mean, high, low), analyst count, current-year EPS and revenue consensus | Yahoo Finance (`yfinance`, unofficial) | Yahoo ToS §2(d) forbid automated collection. Owner approved use for analyst and street data on 2026-12-22 and accepts Yahoo's terms risk; this is recorded as the basis, distinct from D32 (prices). Raw responses are kept git-ignored under `data/valuation-accuracy/raw/yfinance`; every value carries retrieval time and as-of date | Used for the valuation-accuracy research only, not for product pages |
| Same | Finnhub | Free tier needs an API key. Price targets and estimates are paid. Key not created without the owner | Not used. Unavailable |
| Same | Alpha Vantage | Key required (free tier is 25 calls per day). Redistribution limited | Not used. Unavailable |
| Same | FMP | Key required, estimates paid on the free tier | Not used. Unavailable |
| Street figures from an owner export | CSV import with `source`, `retrieved_at`, `as_of` on every row | Depends on the export's own licence, which the owner states | Supported by `street-status --csv`. Nothing is imported by default |

Result: Finnhub, Alpha Vantage and FMP remain unavailable (keys or paid estimates). Street fields come from yfinance on the owner's accepted terms basis above. Fields a source did not return stay unavailable with a reason.
