# Roadmap

## Done

- Forecast of UFCF from revenue inputs.
- Working capital in the forecast; opening NWC is set on the same revenue share as year 1.
- No tax credit on negative EBIT.
- Valuation with terminal value, implied share price, and debt, cash and share inputs.
- Command-line flow that collects historical revenues.

## Done (v0.2.0, 2026-12-06)

- `main` is the default branch; `v2` is merged (PR #1).
- WACC build-up (CAPM cost of equity, after-tax cost of debt, market-value weights).
- WACC x terminal growth sensitivity grid, in the API and the CLI.
- Optional mid-year discounting convention.
- CLI: the working-capital prompt asked for a *change* in NWC but the model uses the NWC *level*; the prompt now says so.

## Next

1. Non-interactive input: read assumptions from a JSON or TOML file, so runs are reproducible.
2. Use the historical revenues the CLI collects (it currently uses only the last one), e.g. to suggest a starting growth rate.
3. Exit-multiple terminal value as an alternative to Gordon growth.
