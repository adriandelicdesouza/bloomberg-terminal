# Roadmap

## Done (v1 proof of concept)

- Black-Scholes-Merton for European options, with continuous dividend yield.
- Cox-Ross-Rubinstein binomial tree for American options, with finite-difference Greeks, and a Leisen-Reimer reference shown beside it.
- Implied volatility solver.
- FastAPI web app and JSON API: quote, expiries, market chain, price, implied vol, and a multi-expiry volatility surface.
- Ticker validation before any network call, a per-client rate limit, and a bounded ticker cache.
- Beginner UI: input tooltips, glossary, a guide to reading the surface, and expected move on results.
- Served at options.delicsouza.com behind Cloudflare Access, and listed on the homeserver dashboard.

## Done (equity intelligence, `nd_geometry`)

- Option-implied density with raw-mass, negative-mass, mean-forward and extrapolation diagnostics and tolerances.
- Validity flag on the option density, and a cap on the mass in each wing beyond the quoted strikes.
- DCF belief densities with per-year inputs, a built WACC with setup-time feasibility checks, and explicit driver-class correlation priors.
- Combined view with a labelled product, a mixture, and a scale-free overlap check. It runs on a two-worker background pool (at most eight pending), so the request does not block.
- Shared quote-acceptance rule for the market table, surface and density.
- Methodology and known limits in `docs/METHODOLOGY.md`.
- Tests for `nd_geometry` with golden values for RND, DCF and reverse DCF.
- Lint gate: `ruff check src tests` passes with E501 and B905 enforced.
- Dead helpers removed: `nd_geometry` `baseline`, `dashboard`, `history`, `refine` and `topology`.

## Open

- Calibration of the belief bands: the NFLX backtest covers about 44% of outcomes in an 80% band, and no width is validated (issue #8).
- Correlation classification for the combined defaults (issue #6).
- One pricing implementation: `nd_geometry/option_combine.py` still carries its own Black-Scholes and IV code and inserts `src/` into `sys.path`. Both packages should import one implementation from a declared dependency.
- Background job persistence: combined results are not kept across restarts (issue #17).
- Untracking the SEC cache files in `.cache/` and the `egg-info` directory from git. This needs owner approval (issue #21).
- Options data provenance: volume, open interest, per-quote timestamps and contract multiplier, with provenance tags.

## Next

1. Fill the empty package stubs. `analytics`, `backtesting`, `flow`, `portfolio`, `risk` and `strategies` contain only `__init__.py`. Start with `risk` (portfolio Greeks) and `strategies` (payoff diagrams).
2. Consolidate signals. Mispricing logic lives in `pricing/signals.py`, and `signals/` is an empty package. Pick one home.
3. Payoff diagrams for single-leg and multi-leg positions.
4. Signal validation over 5, 10 and 20 trading days, out of sample and with costs, before any composite score.
5. Web tests against the endpoints. Tests currently call functions directly because `httpx` is not in the requirements.
6. Short-expiry tests for 0 to 1 day options, covering the theta-bump fix.
7. Options chain from the Bloomberg-style terminal, if the terminal exposes one. The quote already comes from there.
8. Live chains and streaming, deferred until one-ticker-on-demand is validated.
