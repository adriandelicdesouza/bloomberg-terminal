# dcf-core

A small Python package for discounted cash flow valuation.

## What it does

- `forecast.py`: projects unlevered free cash flow (UFCF) from a starting revenue and growth inputs.
- `valuation.py`: discounts the forecast, adds a terminal value, and computes enterprise value, equity value and implied share price.
- `wacc.py`: WACC build-up from a CAPM cost of equity, an after-tax cost of debt and market-value weights.
- `sensitivity.py`: implied share price over a WACC x terminal growth grid (cells where WACC <= g are marked n/a).
- `__main__.py`: an interactive command-line entry point (`cli.py` is an empty placeholder).

Options: `calculate_dcf(..., mid_year=True)` discounts the forecast cash flows from mid-year; the terminal value stays discounted from the end of the final year.

Inputs collected by the CLI include five historical revenues (the last one is the starting revenue), per-year growth, EBIT margin, tax, D&A, capex and net working capital as a share of revenue, then WACC (typed in or built from CAPM inputs), terminal growth, debt, cash and shares outstanding. It can print a 5 x 5 sensitivity table around the chosen WACC and growth.

## Run

```bash
python -m dcf_core
```

Tests live in `tests/` (`python -m pytest`).
