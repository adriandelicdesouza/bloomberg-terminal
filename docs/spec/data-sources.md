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
| Economics | BLS, BEA, Bank of Canada Valet, StatCan, ECB, World Bank, IMF, EIA (free key) | free | `ECO`. Terms and limits per source in the table below; `packages/data/src/platform_data/source_status.py` holds the enablement flags |
| FX research | Dukascopy | free | Forex research bars (Parquet) |
| Identifiers | OpenFIGI (free key) | free | Symbol mapping |
| News | GDELT; existing RSS feeds | free | Headlines for the digest |
| **Not available free** | Options flow (sweeps and blocks), real-time quotes, full historical option chains, CME FedWatch | paid | Show as unavailable. Never fake them |

## Economics sources: terms and limits (issue #720, checked 2026-12-22)

Enablement lives in `platform_data/source_status.py`. A source with status `unverified` or `excluded` is not enabled and gets no live adapter.

| Source | Status | Enabled | Terms | Rate limit | Notes |
|---|---|---|---|---|---|
| FRED | verified | yes (key pending) | Free key; use permitted | Documented API limits | FRED API key expired. Owner must supply a new key. Not set in repo or env. Keyless CSV still works |
| Bank of Canada Valet | verified | yes | Public API | Client limit 1 req/s | Wired in `app/worker/econ.py` |
| BLS v2 | verified | no | Public; no use restriction on the API features page | 500 queries/day with key; 50 series and 20 years per query | Built, not wired |
| World Bank Indicators | partial | no | Website terms; CC BY 4.0 attribution not confirmed on the fetched page | None published; client 2 req/s | Built, not wired |
| ECB Data Portal | partial | no | Reuse permitted with attribution (ECB disclaimer page, checked 2026-12-22) | Not stated on pages checked; client 1 req/s | Downloads page returned 404 on check; endpoint unconfirmed. Do not enable |
| BEA API | unverified | no | Signup page: free key, no published limits; Terms of Service PDF not readable | Not published | Do not enable until the ToS PDF is read |
| IMF | excluded | no | Terms prohibit systematic or automated download without written permission | n/a | No adapter is built. Do not build without written permission |
| EIA v2 | not re-checked | no | Free key | Client 1 req/s | Built, not wired; re-check before enabling |
| StatCan | not re-checked | no | Open licence | Not confirmed | Built, not wired; re-check before enabling |

Terms pages used: https://www.imf.org/en/About/Copyright-and-Terms, https://www.ecb.europa.eu/home/disclaimer/html/index.en.html, https://apps.bea.gov/API/signup/, https://www.bls.gov/bls/api_features.htm.
