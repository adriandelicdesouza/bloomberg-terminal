# options-pricing-model

Options pricing PoC with its own web front end and JSON API. One ticker at a time, pulled on demand and cached.

## What it does

- Black-Scholes-Merton for European options, with continuous dividend yield `q`.
- Cox-Ross-Rubinstein binomial tree for American options.
- Greeks: closed form for BSM, finite difference for the tree.
- Implied vol solver (Brent root finding).
- Model vs market: price gap in $ and %, and IV gap.
- Single-expiry smile, and a multi-expiry volatility surface.
- Stock quote from the Bloomberg-style terminal on the same server, with yfinance as fallback.
- Every output comes with plain-language explanations.

### Equity intelligence (`nd_geometry`, `/combined`)

The `/combined` page and `/api/combined/{ticker}` compare two views of one stock:

- an **option-implied risk-neutral density** of the price at expiry, from the smile across strikes (Breeden-Litzenberger), reported with its raw mass, negative mass, mean-versus-forward error and extrapolated mass, and with warnings when a tolerance is exceeded;
- a **DCF belief density** of fair value per share, from filings-based driver ranges, sampled with a Gaussian copula.

It also reports the product and mixture of the two, a reverse DCF, and a hull of the model's outputs. The product is a heuristic agreement score, not a probability of an outcome.

The method, its tolerances and its known limits are in [docs/METHODOLOGY.md](docs/METHODOLOGY.md). The belief bands are not yet calibrated: the backtest on the NFLX fixture covers about 44% of outcomes within an 80% band (see issue #8).

## Layout

```
src/options_platform/
  domain.py                 pydantic types for contracts and quotes
  data/market_data.py       provider interface, yfinance adapter, disk cache
  data/quotes.py            the one quote-acceptance rule (two-sided, uncrossed, spread, intrinsic)
  pricing/bsm.py            BSM price and Greeks
  pricing/binomial.py       CRR tree
  pricing/greeks.py         finite-difference Greeks
  pricing/implied_vol.py    IV solver
  pricing/signals.py        mispricing signals
  pricing/smile.py          single-expiry smile
  web/app.py                FastAPI JSON API + static file serving
  web/static/               index.html, style.css, app.js, plotly.min.js
src/nd_geometry/            DCF beliefs, option density, combined view, reverse DCF, backtest
  option_combine.py         option-implied density and its diagnostics; product and mixture
  dcf.py, filings.py        cash flows, driver ranges from SEC XBRL facts, WACC feasibility
  correlation.py            driver classes and Gaussian-copula priors
  density.py, analysis.py   belief sampling and output envelopes
  probability.py            risk events and quantile profiles
tests/                      offline tests (options_platform and nd_geometry)
docs/METHODOLOGY.md         methods, tolerances and known limits
```

## Setup

```
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run

```
PYTHONPATH=src .venv/bin/uvicorn options_platform.web.app:app --host 127.0.0.1 --port 5002
```

Then open `http://127.0.0.1:5002`. On the server it runs as the user service `options-web.service`.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/quote/{ticker}` | Stock price and change |
| GET | `/api/expiries/{ticker}` | Listed expiry dates |
| GET | `/api/market/{ticker}?expiry=YYYY-MM-DD` | Spot, rate, realized vol, option chain |
| POST | `/api/price` | Price, Greeks, comparison, explanations |
| POST | `/api/iv` | Implied vol from a market price |
| GET | `/api/surface/{ticker}?n_expiries=6` | Implied vol grid across strike and expiry |
| GET | `/api/combined/{ticker}` | Option density, DCF beliefs, product, mixture, reverse DCF and hull. About 30 s cold: returns 202 while it computes, so poll the same URL until it returns 200 |
| GET | `/api/health` | Liveness |

Ticker path parameters must match `^[A-Z][A-Z.-]{0,9}$`. Anything else returns 400 before any network call.

## Tests

```
.venv/bin/python -m pytest -q
```

Tests run offline. Coverage of the package, measured with `pytest --cov`: `nd_geometry` 40% of statements, `options_platform` 70%. The modules `baseline`, `dashboard`, `history`, `refine` and `topology` in `nd_geometry` have no importers in this repository and are not exercised by the tests; they are standalone helpers, not entry points.

They cover textbook prices, put-call parity, finite-difference vs closed-form Greeks, binomial convergence to BSM, implied vol round trips and refusals, quote acceptance, surface filtering, ticker validation, cache bounds, the option density (lognormal recovery and diagnostics), the DCF arithmetic against a hand computation, WACC feasibility, the correlation priors, and quantile-profile correlation slicing.

## Notes and limits

- Default vol is 30-day realized vol, a rough stand-in for implied vol.
- Risk-free rate comes from `^IRX` (13-week bill), converted from percent.
- Free data can be delayed or incomplete. Missing fields show up as notes on the page.
- The surface uses out-of-the-money two-sided mids and interpolates between them. Blank regions are outside the data.
- Dividend yield `q` is the trailing 12-month cash dividend divided by spot, from yfinance history. The market panel loads it into the q field. Every price, IV, surface and combined response states the q it used and whether it was supplied or assumed. q is assumed to be 0 only when no dividend history came back. The yield is a proxy: it ignores special dividends and forward changes (issue #14).
- The NFLX belief backtest covers 44% of outcomes within an 80% band (issue #8). No width is validated.
- Latency: `/api/combined` takes about 30 s cold. It runs on a two-worker background pool, at most eight pending; jobs are not persisted across restarts (issue #17).
- The application has no authentication or rate limiting in code. Deployment is expected to sit behind Cloudflare Access. That configuration is outside this repository and has not been verified here. Compute endpoints are capped only by the ticker pattern and a bounded cache.
- A Bloomberg data source can be added later by implementing `MarketDataProvider`.
- The NFLX cache location is `.cache/` in the repository, or `ND_CACHE_DIR` if set. It is not relative to the working directory. Tracked cache files in git still need removing (issue #21).

## Roadmap

See [ROADMAP.md](ROADMAP.md).
