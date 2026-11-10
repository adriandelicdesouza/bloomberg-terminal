# Roadmap

## Done

- Forecast of UFCF from revenue inputs.
- Valuation with terminal value, implied share price, and debt, cash and share inputs.
- Command-line flow that collects historical revenues.

## Next

1. Choose a default branch. The current branch is `v2`.
2. Check whether the forecast accounts for working capital. The Bloomberg-style terminal's DCF does not yet, so the two should agree.
3. Share the WACC logic with the terminal's DCF, or document why they differ. The two currently implement the valuation separately.
