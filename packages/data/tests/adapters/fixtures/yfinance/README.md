Fixtures for the yfinance adapter (#74).

Captured on 2026-12-07 with one throttled live run through the adapter's
`YFinanceBackend` (AAPL, yfinance 1.4.1). Trimmed: history keeps the last 20 rows of a
one-month window, the quote keeps 4 fields, expiries keeps the first 5 dates, and the
chain keeps the first 6 calls and 4 puts of the first expiry.
- `history_ok.json`, `quote_ok.json`, `expiries_ok.json`, `chain_ok.json`

Hand-built (error shapes, not captured): `history_empty.json`, `history_bad_close.json`,
`quote_empty.json`, `quote_no_price.json`, `expiries_bad_date.json`.
