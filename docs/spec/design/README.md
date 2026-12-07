# Terminal design reference (approved 2026-12-06)

Adrian approved this mockup as the frontend design reference for the unified platform. It is
private to Adrian, so agents may not be able to open it:
https://claude.ai/artifact/2hpVmMcNjMAa6A12Tn3wyR

The source is in [`terminal-mockup.dc.html`](terminal-mockup.dc.html). It is a design-canvas
component (HTML template plus a small JS class) and does not run on its own. Read it for the
layout, colours, codes and panel contents. Every number in it is sample data.

## Visual style

- **Base**: pure black background with a compact monospace font, dense layout and tight line height.
- **Labels**: amber (#FFA028), with numbered rows in the form `11) Field`.
- **Values**: white.
- **Changes**: green (#2EE85A) for up and red (#FF3B3B) for down, always with a sign or arrow so colour is not the only cue.
- **Panel headers**: an amber bar with black bold text and a ▾ marker.
- **Table column headers**: dark-grey bars (#2B2B2B).
- **Security quote strip**: two lines on every security page.
  - Line 1: ticker and exchange, currency, arrow with last price and change, bid/ask, and size.
  - Line 2: `At` time, `Vol`, `O`, `H`, `L`, `Val`.
  - Other pages show a portfolio strip instead.
- **Title bar**: an amber context block on the left ("AAPL US Equity"), then `94) Back`, `95) Export`, `96) Settings`, and a red function block on the right ("Valuation").
- **Subtitle**: the company name and identifier in amber.
- **Function tabs**: numbered grey tabs inside a function only, with the active tab lighter.
- **Status bar**: key hints and a breadcrumb of recent pages.

## Navigation

- **Command line**: the command line at the top is the only global navigation. It has no placeholder and no autocomplete suggestions.
- **Enter** runs the line.
- **Esc** clears the line. Esc on an empty line goes back, and so do `BACK` and `94`.
- **Numbered tabs**: a number opens that tab inside a function (`3` gives the vol surface, `3.2` a surface sub-tab).
- **Mouse**: tabs, numbered rows, links and HELP codes are all clickable, and do the same as typing them.
- **History**: the app keeps a history stack that stays in sync with the browser's back and forward.

## Codes and screens

| Code | Screen |
|---|---|
| `PORT` | Holdings (class, qty, ccy, last, USD market value, day and total P&L, fair-value gap, TP/SL), allocation vs target, holding warnings (notifications paused) |
| `<TICKER>` / `1` | Valuation: erp_engine fair value vs prior run, belief band, three-engine audit, signals, AI narrative draft |
| `<TICKER> OPT` / `2` | Chain, model vs market, IV, Greeks |
| `<TICKER> SURF` / `3` | Vol surface (see below) |
| `<TICKER> FA` / `5` | Statements from SEC XBRL (every cell links to filing and tag), ratios and quality, 13F ownership, Form 4 insiders, FINRA short interest |
| `TRD` | Manual trade entry with TP and SL, trades and orders list with FX to USD |
| `FX` | EUR/USD chart with EMA/SMA, research ledger of walk-forward runs |
| `RATES` | UST curve today / 1W / 1Y with a table, key rates and spreads with sources |
| `WIRP` | FOMC meeting-by-meeting implied rate and P(cut, hold, hike), Kalshi vs Polymarket with a gap flag, implied path chart |
| `PRED` | Economics and policy prediction markets (venue, yes %, 24h change, volume, close, linked page) |
| `JOBS` | Scheduled jobs: schedule, last run, result, next run |
| `HELP` | Clickable code list |
| Planned | `WL`, `ALRT`, `NEWS`, `ECO`, `GIS`, `VOLS` |

### Vol surface (`<TICKER> SURF`)

- **Sub-tabs**: Vol Table, 3D Surface, Smile, Term, Skew, Forwards, Dividends, Prices.
- **Control row**:
  - Moneyness or Delta axis (`M`);
  - Listed Expiries or Tenors (`E`);
  - Local Vol, Strikes and Match Scales;
  - IV30, IV rank and IV percentile;
  - Side, Date (Live or stored) and As-of.
- **Cursor slicing**: hovering a surface cell sets the slice. A white line runs along tenor at the cursor's moneyness, and a blue line runs along the axis at the cursor's tenor. The pin shows the selected point. The side panels follow it: "Volatility vs Term" at the cursor's moneyness or delta, and "Volatility vs Moneyness (or Delta)" at the cursor's tenor.
- **Drag to rotate** and a hover crosshair are part of the same surface (PR #232).
- **3D surface**: coloured by IV level green to red, with a legend. The ATM line is highlighted, raw quotes show as dots, and the region beyond the last listed expiry is shaded and labelled as extrapolated.
  - **Rotate**: press and drag on the surface to rotate it (horizontal drag turns it, vertical drag tilts it). Faces are painted back to front. `0` resets the view.
  - **Crosshair**: move the cursor over the surface and the nearest grid vertex is marked. Two dashed lines run across the surface: one along the moneyness or delta axis at that expiry, and one along the expiry axis at that moneyness. The readout line below the chart gives the axis value, expiry, IV and the ATM IV for that expiry.
  - **Linked charts**: the same expiry is marked on the Term Structure chart. The Smile and Skew charts follow the hovered expiry and moneyness when built.
  - Leaving the surface clears the crosshair. Keep the surface and the linked readouts in sync: a hover never changes a value, only highlights it.
- **Key hints**: `C` chain, `P` price, `M` axis, `E` expiries, `0` reset view, `T` stored dates.
- **Term structure**: Contango or Backwardation, 3M/30D, spread, a chart, a tenor table and a 3M smile.
- **Implied vs realized**: IV30, IV90, HV20, IV-HV and IV30/IV90, with 1Y history.
- **Rich/cheap**: across holdings and watchlist, showing IV30, IVR, IVP, rich/cheap, 30-90, 25D skew, HV20 and IV/HV.
- **Option calculator**: European BS or American CRR, giving price and Greeks.
- **Options flow**: not available on free data. Show it as unavailable and never fake it.
