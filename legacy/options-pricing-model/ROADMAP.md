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

- Implied share price from a fitted-smile density, with wing and thin-fit disclosure (#46).
- Decisions on the owner-decision issues are recorded in `docs/DECISIONS.md`.

## Open

Each item below is blocked on data or an owner decision. Nothing else from the open issue list is outstanding.

- Belief bands under-cover: held-out coverage of the 80% band is 0.65 at the widest width tested (3.0); see
  `docs/CALIBRATION_PROTOCOL.md` (issues #8, #28, #36). Next: recalibrate the belief distributions, not just the width.
- Signal validation (#45) ran: no out-of-sample edge, and 74 of 83 signals are short. Next: a less one-sided signal.
- Historical option chains: none available free; `scripts/snapshot_chains.py` archives them daily from now on.
- Hull volume is not stable across direction counts for the multi-output hull (issue #41).
- Background job persistence: combined results are held in memory and are lost on restart (issue #17).
- Options data provenance: volume, open interest and per-quote timestamps are not supplied by yfinance, so they stay unknown. The contract multiplier defaults to a labelled convention (issues #42, #43).

Done on this branch: the single BSM and IV implementation, the removal of the tracked SEC cache and `egg-info` from git (issue #21), and the dividend, quote-rule, cache-location and rate-limit items.

## Next

1. Fill the empty package stubs. `analytics`, `backtesting`, `flow`, `portfolio`, `risk` and `strategies` contain only `__init__.py`. Start with `risk` (portfolio Greeks) and `strategies` (payoff diagrams).
2. Consolidate signals. Mispricing logic lives in `pricing/signals.py`, and `signals/` is an empty package. Pick one home.
3. Payoff diagrams for single-leg and multi-leg positions.
4. Signal validation over 5, 10 and 20 trading days, out of sample and with costs, before any composite score.
5. Web tests against the endpoints. Tests currently call functions directly because `httpx` is not in the requirements.
6. Short-expiry tests for 0 to 1 day options, covering the theta-bump fix.
7. Options chain from the Bloomberg-style terminal, if the terminal exposes one. The quote already comes from there.
8. Live chains and streaming, deferred until one-ticker-on-demand is validated.
