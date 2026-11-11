# Roadmap

## Done

- DCF with granular assumptions: growth by year, margins, tax, D&A, capex, working capital, and terminal growth.
- WACC built from risk-free rate, beta, equity risk premium and debt spread, with a preview.
- Net debt from total debt less cash and liquid investments.
- Revenue growth fade from years 6 to 10, toward terminal growth.
- Year-by-year FCF table and sensitivity grids for WACC and terminal growth.
- Cloudflare Access in front of the terminal.
- Tests for historical period handling.

- Engine audit (Nov 2026): share counts, net debt, cash-conversion gap, market-based WACC, quality flags.
- Accessibility pass: keyboard nav, labels, contrast, focus, command bar.
- Live prices over wss:// through the tunnel.

## Next

1. Remove `backend/main.py.bak-sec`. A backup of `main.py` is committed alongside it.
2. Tests for `/api/dcf/calculate` input validation (the 400 paths).
3. Document the classic DCF page's assumption fields in the README (the engine's are documented).
4. Known gap: free cash flow does not include a working-capital change in the same way a full model would. State this in the UI until it is resolved.
5. Document `/api/stock/{ticker}`. The options lab reads quotes from it.
