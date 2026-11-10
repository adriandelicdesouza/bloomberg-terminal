# options-pricing-model

Options pricing PoC. One ticker at a time, pulled on demand and cached. No live chains yet.

## What it does

- Black-Scholes-Merton for European options, with continuous dividend yield `q`.
- Cox-Ross-Rubinstein binomial tree for American options.
- Greeks: closed form for BSM, finite difference for the tree.
- Implied volatility solver (Brent root finding).
- Model vs market comparison: price gap in $ and %, and IV gap.
- Single-expiry volatility smile.
- Streamlit page as the front end. All maths lives in `src/options_platform/pricing/`.

## Setup

```
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
pip install -e .
```

## Run the page

```
.venv/bin/streamlit run app/streamlit_app.py
```

Type a ticker in the sidebar and click **Fetch market data**. Every input can be overwritten by hand. Without a fetch, type everything in.

## Tests

```
.venv/bin/python -m pytest -q
```

Tests run offline. They check textbook prices, put-call parity, finite-difference vs closed-form Greeks, binomial convergence to BSM, implied vol round trips, and cache behaviour.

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
app/streamlit_app.py        front end
tests/                      offline tests
```

## Notes and limits

- Default vol is 30-day realized vol from the fetch. It is a rough stand-in for implied vol, not a forecast.
- Risk-free rate comes from `^IRX` (13-week bill), converted from percent.
- yfinance can be delayed or incomplete. Missing fields show up as notes in the page.
- A Bloomberg source can be added later by implementing `MarketDataProvider`.