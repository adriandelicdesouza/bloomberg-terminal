# Roadmap

## Done (v1 proof of concept)

- Black-Scholes-Merton for European options, with continuous dividend yield.
- Cox-Ross-Rubinstein binomial tree for American options, with finite-difference Greeks.
- Implied volatility solver.
- FastAPI web app and JSON API: quote, expiries, market chain, price, implied vol, and a multi-expiry volatility surface.
- Beginner UI: input tooltips, glossary, a guide to reading the surface, and expected move on results.
- Served at options.delicsouza.com behind Cloudflare Access, and listed on the homeserver dashboard.

## Next

1. Fill the empty package stubs. `analytics`, `backtesting`, `flow`, `portfolio`, `risk` and `strategies` contain only `__init__.py`. Start with `risk` (portfolio Greeks) and `strategies` (payoff diagrams).
2. Consolidate signals. Mispricing logic lives in `pricing/signals.py`, and `signals/` is an empty package. Pick one home.
3. Payoff diagrams for single-leg and multi-leg positions.
4. Web tests against the endpoints. Tests currently call functions directly because `httpx` is not in the requirements.
5. Short-expiry tests for 0 to 1 day options, covering the theta-bump fix.
6. Options chain from the Bloomberg-style terminal, if the terminal exposes one. The quote already comes from there.
7. Live chains and streaming, deferred until one-ticker-on-demand is validated.
