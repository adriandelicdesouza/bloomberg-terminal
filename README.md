# Open-Source Bloomberg Financial Terminal

A self-hosted financial analysis platform for market data, valuation, and equity research.

> **Unified platform.** This repository is becoming Adrian's single private investment platform.
> The plan is in [docs/spec/](docs/spec/README.md), and agent rules are in [CLAUDE.md](CLAUDE.md).

## Overview

This project is an open-source financial terminal designed to provide Bloomberg-style functionality through a lightweight, self-hosted application.

The platform focuses on:

* Market and company data
* Equity valuation
* Discounted Cash Flow (DCF) analysis
* Historical financial analysis
* Financial metrics and ratios
* Automated valuation calculations
* A web-based interface
* Local caching to reduce unnecessary API requests

## Features

### DCF Valuation

The DCF engine provides:

* Historical revenue analysis
* Revenue CAGR calculations
* Historical financial periods
* Revenue growth calculations
* Forecast-period assumptions
* Free cash flow projections
* Discounted cash flow calculations
* Terminal value
* Enterprise value
* Equity value
* Implied valuation metrics

Historical CAGR calculations use complete chronological data to ensure the correct number of periods is applied.

### Data

The application retrieves financial information from external market-data providers and processes it into normalized datasets for analysis.

Data caching is used where appropriate to improve performance and reduce repeated requests.

### Backend

The backend is written in Python and provides API endpoints for:

* Market data
* Company information
* Historical financials
* DCF calculations
* Valuation metrics

### Frontend

The frontend provides a terminal-style interface for navigating financial information and performing valuation analysis.

## Project Structure

```text
bloomberg-terminal/
├── backend/
│   ├── main.py                 # FastAPI app: quotes, macro, news, alerts, classic DCF, static files
│   ├── valuation_defaults.py   # shared valuation defaults and formulas (classic DCF and engine)
│   ├── engine_api.py           # /api/engine: valuation engine jobs (belief DCF, polytope, options, audit)
│   ├── signals_api.py          # /api/signals: confluence signal jobs and rescoring
│   ├── signals_engine.py       # signal families and the single scoring implementation
│   ├── options_api.py          # /api/options: options lab
│   ├── portfolio_api.py        # /api/pf: portfolio v2 (ledger, holdings, history, stats)
│   ├── portfolio_engine.py     # ledger and portfolio arithmetic
│   ├── portfolio_stats.py      # performance and risk statistics
│   ├── seed/                   # first-run portfolio data
│   └── vendor/                 # vendored packages, imported from backend/vendor:
│       ├── nd_geometry/        #   belief DCF, polytope, filings reader (from the n-dimm-sens project)
│       ├── erp_engine/         #   deterministic Decimal valuation engine (equity research platform)
│       ├── dcf_core/           #   small end-of-period DCF kernel
│       └── options_platform/   #   option pricing, implied volatility, market data
├── frontend/                   # index.html plus static/ (page scripts, options lab, theme)
├── data/                       # runtime data and caches (git-ignored): SQLite, portfolio, SEC and option caches
├── docs/                       # method notes (SIGNALS.md)
├── tests/
├── requirements.txt
└── README.md
```

## Development

### Clone the repository

```bash
git clone <repository-url>
cd bloomberg-terminal
```

### Create the virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

On Windows:

```powershell
.venv\Scripts\Activate.ps1
```

### Install dependencies

```bash
pip install -r requirements.txt
```

### Run the backend

```bash
python backend/main.py
```

## Testing

Run the test suite with:

```bash
pytest
```

Run the DCF historical-period tests specifically:

```bash
pytest tests/test_dcf_historical_periods.py
```

## DCF Historical Calculations

Historical growth calculations are based on chronologically ordered financial data.

For values:

```text
Year 1 → Year 2 → Year 3 → Year 4
```

the CAGR is calculated over three periods:

```text
CAGR = (Year 4 / Year 1)^(1 / 3) - 1
```

The implementation therefore distinguishes between the number of observations and the number of periods between those observations.

## Classic DCF assumptions

The classic DCF page (`/api/dcf/{ticker}` for history and defaults, `POST /api/dcf/calculate` for the
value) is a single-scenario, end-of-period FCFF model. Every default comes from
`backend/valuation_defaults.py`, which the valuation engine shares.

| Input | Default | Notes |
|---|---|---|
| History | SEC 10-K company facts (us-gaap), last 10 fiscal years | Non-US listings (`RY.TO`) and non-SEC filers are refused with a specific message; use the US ticker if there is one |
| Revenue growth, years 1-5 | method selector: average, median, 5-year CAGR or 3-year average of history | |
| Revenue growth, years 6-10 | halfway between the years 1-5 rate and terminal growth | |
| EBIT margin, D&A %, capex % | method selector over history (CAGR falls back to the average) | |
| Tax rate | normalised: median of the last 5 usable years, held to 0-40% | A year is usable when pretax income is positive and the effective rate is 0-50%. Loss years, tax benefits and one-off spikes are listed and left out. Fewer than 3 usable years blend toward 25%; none gives 25% |
| Working capital | 0% of revenue change | |
| Terminal growth | 2% | Must be below WACC; the calculator accepts -2% to 5% |
| Risk-free rate | US 10-year Treasury: FRED DGS10, else Yahoo ^TNX, else 4.5% | |
| Beta | Yahoo 5-year monthly beta, Blume-adjusted (0.67 b + 0.33), held to 0.5-2.0 | 1.0 when unavailable |
| Equity risk premium | 4.25% | Damodaran's implied ERP for the S&P 500 |
| Cost of debt | risk-free + 1.5%, after tax at the normalised rate | |
| WACC | market-value weights; debt weight capped at 50% | No debt: WACC = cost of equity |
| Net debt | total debt - cash and short-term investments - long-term marketable securities | Differs from the engine, which uses cash and short-term investments from filings only; both pages say so |
| Shares | Yahoo shares outstanding, else market cap / price | Never 1; without a count the page refuses per-share output |
| Discounting | end of period, Gordon terminal value on year-N FCF | Same result as `dcf_core` on identical inputs (tested) |

The calculator refuses invalid input with HTTP 400 naming the field (non-numeric, non-finite, out of range,
WACC not above terminal growth). Each result carries `diagnostics`: PV of explicit FCF, PV of terminal value,
terminal share of EV, EV, net debt, equity value, value per share, WACC, terminal growth, their spread, and
flags for a high terminal share (> 75%), a thin spread (< 3 points), negative FCF, extreme growth or margins,
and negative equity. Flags describe the result; they never change it.

## Valuation engine assumptions

The Valuation Engine and the confluence signals value each company from its SEC filings (XBRL company facts).

| Input | Basis |
|---|---|
| Revenue growth, EBIT margin | median of the latest three fiscal years, range over five |
| Tax, capex, D&A | mean of the latest three fiscal years, range over five |
| Cash-conversion gap | NOPAT + D&A - (operating cash flow - stock pay), net of a 10% working-capital drag; median, bounded -4% to 8% of revenue |
| Risk-free rate | US 10-year Treasury (FRED DGS10, else ^TNX), +/-0.75% |
| Beta | Yahoo 5-year monthly beta, Blume-adjusted (0.67 b + 0.33), held to 0.5..2.0, +/-0.25 |
| Equity risk premium | 4.25% (3.75% to 5.5%): Damodaran's implied ERP for the S&P 500, 4.23% at the start of 2026 |
| Cost of debt | risk-free rate + 1.5% (0.75% to 3.5%) |
| Debt weight | total debt / (debt + market cap), capped at 50% |
| Terminal growth | 2% (1% to 3%) |
| Horizon | 10 years, growth fading linearly to at most 3% |
| Shares | latest cover-page count, else diluted average, if under 400 days old; else market cap / price |
| Net debt | debt less cash and short-term investments at the latest date with both; market total debt if filings use non-standard debt tags |

Each run carries data-quality flags. The signals page leaves the DCF out for banks, brokers, insurers and loss-makers, and halves it
for flagged data (large cash-conversion gap, stale balance sheet, share mismatch, leverage above 50%). It also reports the median
DCF-to-price gap, and can rank names relative to it to remove the model's market-wide bias. The signal weights and
thresholds are hand-set and not backtested; see [docs/SIGNALS.md](docs/SIGNALS.md).

The engine's AUDIT tab values the base case three ways (the polytope model, `erp_engine`, `dcf_core`). The run is
marked FAIL when `erp_engine` differs from the polytope model by more than 2%, or `dcf_core` (end-of-period
discounting) by more than 10%.

## Security and network

- **Bind address.** The server listens on `0.0.0.0:8080` (`TERMINAL_HOST`, `TERMINAL_PORT`) so LAN and Tailscale
  clients reach it directly; the Cloudflare tunnel connects over loopback. Setting `TERMINAL_HOST=127.0.0.1` limits it
  to the tunnel and this machine. Changing the default changes network exposure and needs the owner's approval.
- **Write protection.** `POST`, `PUT` and `DELETE` requests under `/api/` change state or start jobs (portfolio trades,
  targets, groups and config; alerts; signal and engine jobs). They are refused with `401 auth_required` unless:
  - the request comes straight from loopback, a private LAN range or Tailscale (100.64.0.0/10) with no proxy
    headers. Requests through the tunnel carry `CF-Connecting-IP` and are not trusted this way;
  - or it carries the write token in `X-Terminal-Token` or `Authorization: Bearer`. The token is
    `TERMINAL_API_TOKEN`, else the contents of `data/api_token` (git-ignored). Create one with
    `openssl rand -hex 24 > data/api_token && chmod 600 data/api_token`. The page asks for it once and keeps it in
    the browser;
  - or `TERMINAL_TRUST_CF_ACCESS=1` is set and Cloudflare Access authenticated the request. Turn this on only after
    Access protects the hostname.

  `TERMINAL_TRUST_LAN=0` requires the token on the LAN too. Pure computations stay open: `/api/dcf/calculate`,
  `/api/dcf/wacc`, `/api/options/price`, `/api/options/iv` and `/api/signals/rescore`. So do all `GET` requests.
- **SEC contact.** SEC asks automated clients to name a contact in the User-Agent: `www.sec.gov` answers 403
  without one, and the valuation engine will not call SEC without an address. Set `ND_SEC_USER_AGENT` in the service
  environment, or put the line in the git-ignored file `data/sec_user_agent`
  (`echo "Your Name you@example.com" > data/sec_user_agent`), then restart. `/api/health` reports
  `sec_contact_configured`.

## API notes

- `GET /api/stock/{ticker}`: quote and company details. Company metadata can be missing when the provider fails;
  the response then has `partial: true` and null metadata fields. An unknown ticker returns 404. The options lab
  reads quotes from this endpoint.
- `GET /api/dcf/{ticker}`: SEC history and default assumptions. Errors carry `detail.code`: `non_us_listing`
  (422), `not_sec_registered` (404), `no_sec_financials` (422), `sec_unavailable` (503).
- `POST /api/dcf/calculate`, `POST /api/dcf/wacc`: classic DCF value and the WACC preview, from the same formula.
- `POST /api/signals/rescore`: re-score the latest signal run with new weights or thresholds.

## Development Status

The project is under active development. Core valuation functionality is being developed and tested incrementally, with particular attention to calculation accuracy, historical-period handling, and reproducibility.

## Contributing

Contributions are welcome.

When submitting changes:

1. Keep calculations deterministic and reproducible.
2. Add regression tests for calculation changes.
3. Avoid modifying unrelated functionality.
4. Run the test suite before committing.
5. Document material changes to valuation methodology.

## License

This project is open source. See the repository license for the applicable terms.

## Roadmap

See [ROADMAP.md](ROADMAP.md).
