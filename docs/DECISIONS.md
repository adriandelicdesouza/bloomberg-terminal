# Decisions

Decisions taken on the open owner-decision issues, with the reason. Each one can be reversed; the
issue number is the place to argue it.

## Implied price from the option density (#46)

- The density used for implied-price figures is built from a fitted smile
  (`analytics/smile_density.py`), not from raw call mids. Total variance is a quadratic in
  log-moneyness, vol is held flat beyond the quoted strikes, calls are priced with Black-76 on a
  fine grid and differentiated twice. Reason: the second difference of raw mids needs three
  adjacent surviving strikes and goes negative on noisy quotes, which cut the density off wherever
  quotes were filtered (NFLX 2026-12-24: 4 usable strikes, lowest at 55).
- The share of mass outside the quoted strikes is reported and flagged above 25%, and a smile
  fitted from fewer than 6 usable strikes is flagged. The raw-mid density stays as a fallback and
  a diagnostic.
- Known limit: a quadratic in total variance is not guaranteed free of butterfly arbitrage. Negative
  density is clipped and reported (`negative_share`). SVI is the next step if that proves material.
- Quote filters (spread, parity, call/put agreement) are unchanged (#4). On real chains they still
  remove most strikes; relaxing them is a separate decision.

## #29 Invalid option densities

`combine()` computes no product when the option density is invalid (`Combined.option_valid` is
False) and says why in `overlap_warning`. The option and mixture curves are still returned, labelled.
Reason: multiplying a belief into an arbitrage-invalid density gives a number that looks like a
result and is not.

## #30 Correlation priors

"The margin" means `ebit_margin` only, as implemented. The DCF_PRIORS values (0.30, 0.60, -0.20, 0.25)
are judgement priors with no calibration source and are described as such, not as estimates. They
stay until the belief calibration in #8 can test them.

## #31 Wing cap

Keep 5% per wing (lower and upper separately), cut back to the quoted strikes, report the removed
mass. The total of both wings can therefore reach 10% before the cap acts; the 5% total warning in
METHODOLOGY is a warning only. Reason: a per-wing cap cannot hide a one-sided extrapolation behind a
small total.

## #33 Binomial steps

Keep 1001 default steps. The measured tolerance holds up to about 50% vol; the grid is documented in
code. Moving American pricing to Leisen-Reimer is deferred: the reference LR price is already shown
beside the tree.

## #37 Product and mixture

Keep them as labelled heuristic agreement scores. They are never presented as probabilities, and the
product is not computed when the option density is invalid (#29).

## #39 IV solver floor

Keep the shared solver's vega floor (MIN_VEGA = 1e-4). A volatility that cannot be identified from a
price is reported as missing, not as a number.

## #40 Backtest cash-flow proxy

Leave as is. It omits working capital and other reinvestment by design and is not a duplicate of
`dcf.project`. Sharing only the NOPAT term would save two lines and add coupling.

## #42 and #43 Provenance

Implemented: `last_trade_time` is a separate field and is never used as a quote time; the contract
multiplier default of 100 is tagged `convention`, and sourced rows with no number stay `unknown`.

## #44 Strategies

Payoffs stay per share. `dollar_profit(legs, prices, multiplier)` takes the multiplier explicitly, with
no default. American early exercise belongs in pricing, not in the payoff package.

## #17 Job persistence

Combined results stay in memory. This is a single-user service; a restart loses at most a recomputable
result, and the 202-and-poll path covers the latency. Revisit if the service gains more users.

## #41 Hull volume

Hull volume is not reported (its value depends on the direction count). Reinstate only with a fixed
seed set and a spread across seeds.

## Still blocked: #8, #28, #36, #45

Belief calibration and signal validation need daily closes and SEC filings for a basket of tickers.
The fetch needs an SEC contact string in `ND_SEC_USER_AGENT`, which is the owner's personal contact
and is not supplied. Signal validation also needs historical option chains, which a price-only series
cannot provide. Protocol: `docs/CALIBRATION_PROTOCOL.md`.