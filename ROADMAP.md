# Roadmap

## Done (v1 proof of concept)

- Black-Scholes-Merton for European options, with continuous dividend yield.
- Cox-Ross-Rubinstein binomial tree for American options, with finite-difference Greeks.
- Implied volatility solver.
- FastAPI web app and JSON API: quote, expiries, market chain, price, implied vol, and a multi-expiry volatility surface.
- Beginner UI: input tooltips, glossary, a guide to reading the surface, and expected move on results.
- Served at options.delicsouza.com behind Cloudflare Access, and listed on the homeserver dashboard.

## Done (equity intelligence, `nd_geometry`)

- Option-implied density with raw-mass, negative-mass, mean-forward and extrapolation diagnostics and tolerances.
- DCF belief densities with per-year inputs, a built WACC with setup-time feasibility checks, and explicit driver-class correlation priors.
- Combined view with a labelled product, a mixture, and a scale-free overlap check.
- Shared quote-acceptance rule for the market table, surface and density.
- Methodology and known limits in `docs/METHODOLOGY.md`.

## Open issues (see the GitHub issue list)

- Calibration of the belief bands (backtest basis committed, width recommendation derived from held-out data).
- Smoothed binomial scheme for American premia (the step-doubling error estimate is in place).
- Lint gate: E501 and B905 are excluded and still need fixing.
- Untracking the SEC cache binaries and egg-info from git (needs owner approval).
- Cold `/api/combined` runs about 30 s in a background job; the page polls, but the job is not persisted across restarts.

## Next

1. Fill the empty package stubs. `analytics`, `backtesting`, `flow`, `portfolio`, `risk` and `strategies` contain only `__init__.py`. Start with `risk` (portfolio Greeks) and `strategies` (payoff diagrams).
2. Consolidate signals. Mispricing logic lives in `pricing/signals.py`, and `signals/` is an empty package. Pick one home.
3. Payoff diagrams for single-leg and multi-leg positions.
4. Web tests against the endpoints. Tests currently call functions directly because `httpx` is not in the requirements.
5. Short-expiry tests for 0 to 1 day options, covering the theta-bump fix.
6. Options chain from the Bloomberg-style terminal, if the terminal exposes one. The quote already comes from there.
7. Live chains and streaming, deferred until one-ticker-on-demand is validated.
