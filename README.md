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

## Layout

```
src/options_platform/
  domain.py                 pydantic types for contracts and quotes
  data/market_data.py       provider interface, yfinance adapter, disk cache
  pricing/bsm.py            BSM price and Greeks
  pricing/binomial.py       CRR tree
  pricing/greeks.py         finite-difference Greeks
  pricing/implied_vol.py    IV solver
  pricing/signals.py        mispricing signals
  pricing/smile.py          single-expiry smile
  web/app.py                FastAPI JSON API + static file serving
  web/static/               index.html, style.css, app.js, plotly.min.js
tests/                      offline tests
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
| GET | `/api/health` | Liveness |

## Tests

```
.venv/bin/python -m pytest -q
```

Tests run offline. They cover textbook prices, put-call parity, finite-difference vs closed-form Greeks, binomial convergence to BSM, implied vol round trips, cache behaviour and the API explanation logic.

## Notes and limits

- Default vol is 30-day realized vol, a rough stand-in for implied vol.
- Risk-free rate comes from `^IRX` (13-week bill), converted from percent.
- Free data can be delayed or incomplete. Missing fields show up as notes on the page.
- The surface uses out-of-the-money mids and interpolates between them. Blank regions are outside the data.
- A Bloomberg data source can be added later by implementing `MarketDataProvider`.
## Roadmap

See [ROADMAP.md](ROADMAP.md).
