# Roadmap

## Done

- DCF with granular assumptions: growth by year, margins, tax, D&A, capex, working capital, and terminal growth.
- WACC built from risk-free rate, beta, equity risk premium and debt spread, with a preview.
- Net debt from total debt less cash and liquid investments.
- Revenue growth fade from years 6 to 10, toward terminal growth.
- Year-by-year FCF table and sensitivity grids for WACC and terminal growth.
- Cloudflare Access in front of the terminal.
- Tests for historical period handling.
- Shared valuation defaults for the classic DCF and the engine; `/api/dcf/calculate` validation, diagnostics and tests (Nov 2026).
- Classic DCF assumptions and the main API endpoints documented in the README.

- Engine audit (Nov 2026): share counts, net debt, cash-conversion gap, market-based WACC, quality flags.
- Accessibility pass: keyboard nav, labels, contrast, focus, command bar.
- Live prices over wss:// through the tunnel.

## Next

1. Known gap: free cash flow does not include a working-capital change in the same way a full model would. State this in the UI until it is resolved.
2. A walk-forward backtest of the signal families and the DCF belief bands (see docs/SIGNALS.md). Until then the calibration is labelled unvalidated.
