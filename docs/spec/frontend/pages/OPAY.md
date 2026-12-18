# OPAY: Option payoff at expiry

## Chrome

- **Context:** `Options`. **Function:** `Option payoff`.
- **Strip:** the portfolio strip is not shown. The page does not read holdings.

## Panel

One panel, `Option payoff at expiry (OPAY)`.

- A leg table: type (call or put), side (long or short), strike, premium per share, and contracts. Up to four legs. A leg can be removed when there is more than one.
- An optional stock price. When given, the page shows the profit if the stock stays at that price.
- **Calculate** posts the legs to `POST /api/opay/payoff`. Nothing is calculated in the browser.

## Output

From the API response only:

- Net premium in dollars and per share, with the contract multiplier and its source.
- Breakeven prices at expiry, or "none in range".
- A profit line against stock price at expiry, drawn from `chart_points` (numbers for drawing only, never shown as values), and a table of every tenth price with intrinsic value and profit in dollars.
- The note: expiry value per position, before fees, not a forecast.

Rejected input shows the server's reason in `text.down`. An unreachable API shows "API unreachable".

## Rules

- The maths is the strategies payoff module in `packages/options`, per share. The route scales to dollars by the contract multiplier, 100, and states that the multiplier is a convention. No stored contract is read.
- The screen is a paper calculation. It does not book a trade or touch the ledger.
- Premiums are what the user types. The screen does not fetch quotes.
- Inputs travel as typed text. The route parses them with `Decimal`, so the browser never converts a decimal string to a number.

## Analytics (added)

- **Metrics** over the price range shown: max profit, max loss, reward to risk, whether profit is still rising at the top of the range, and the one-standard-deviation expected move (lognormal, from spot, vol and days).
- **Greeks** per leg and for the position (Black-Scholes, European, no dividends). Needs stock price, vol and days; with zero days no Greeks are shown. Rate defaults to 0.
- **Stored quote** lookup by OCC symbol (`GET /api/opay/quote`). It reads the latest stored chain snapshot and shows its bid, ask, last, IV, as-of date and source. It is always labelled delayed. Live quotes are not available on the free sources, so the page never shows one as live. If no valid two-sided quote is stored, the page says unavailable and gives the reason.
