# dcf-core

A small Python package for discounted cash flow valuation.

## What it does

- `forecast.py`: projects unlevered free cash flow (UFCF) from a starting revenue and growth inputs.
- `valuation.py`: discounts the forecast, adds a terminal value, and computes enterprise value, equity value and implied share price.
- `cli.py` and `__main__.py`: an interactive command-line entry point.

Inputs collected by the CLI include starting revenue, growth rates, terminal growth, debt, cash and shares outstanding.

## Run

```bash
python -m dcf_core
```

Tests live in `tests/`.
