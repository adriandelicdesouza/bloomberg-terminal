# Security page shell, tabs and GP

The frame shared by every security code (`<TICKER>`, `VAL`, `OPT`, `SURF`, `DES`, `FA`, `OWN`, `GP`). Each tab's body is in its own file.

## Chrome

- **Context:** `{TICKER} {EXCH} Equity`, for example `AAPL US Equity` or `SHOP CN Equity`. ETFs also say `Equity`, as the mockup does. FX instruments open `FX`, not this page.
- **Function:** the tab title: `Valuation`, `Options`, `Vol Surface`, `Description`, `Financials`, `Ownership` or `Price Graph`.
- **Subtitle:** `{COMPANY NAME}   CIK {cik}`, falling back to `FIGI {figi}` and then the ticker. The mockup shows `CUSIP [CUSIP]`, but CUSIP is licensed data and is not free, so the spec uses CIK or FIGI ([D7](../../01-decisions.md)).
- **Strip:** the quote strip, from `GET /api/instruments/{id}/quote`. It depends on the yfinance terms decision ([#74](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/74)). While no quote source is approved, the strip shows `Quote unavailable: no approved quote source`.
- **Function tabs** (FunctionTabs): `1) Valuation 2) Options 3) Vol Surface 4) Description 5) Financials 6) Ownership`. `GP` is not a numbered tab. It is reached by typing `GP` or from the VAL ▾ menu `Price graph`.

## Resolution

The route `/{SEC}/{FUNC}` resolves `{SEC}` once per session (`GET /api/instruments/resolve`) to an `instrument_id`. Every tab query is keyed by `instrument_id`.

- **Unknown ticker:** the page is not entered; the message is `No security found for X`.
- **Instrument with no price history:** the tabs still render, and each panel shows its own unavailable state.

## GP: Price Graph

- **Panels:**
  - `{TICKER} Price · {range} ▾`. ▾ items: `1M 3M 6M 1Y 5Y Max`, `Line / Candles`, `Show volume`.
  - `Price History ▾`, a table: Date | Open | High | Low | Close | Volume, newest first, rows 11–93, with `MORE`.
- **Chart:** LineChart or CandleChart with the price in `chart.s2`. Volume bars below it in `text.muted`, on their own axis. The x axis is the date. Hover shows the date and OHLC values.
- **Keys:**
  - `L` line, `K` candles, `V` toggles volume, `0` resets zoom;
  - `1M`, `3M`, `6M`, `1Y`, `5Y`, `MAX` set the range (page-local words).
- **API:** `GET /api/instruments/{id}/prices?range=1Y&max_points=5000` returns `{bars: [date, o, h, l, c, v][], source, as_of, adjusted: boolean}`. Proposed for [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112).
- **States:**
  - **Refresh:** 10 min stale time.
  - **Empty:** `No price history`.
  - **Adjusted prices:** a note `Adjusted for splits and dividends`.
- **Replaces:** the stock detail history chart (`/api/stock/{t}/history`, `/api/market/history`).

## Wireframe (shell)

```text
> AAPL SURF 3.2_                                                                                             
AAPL US  $  ↑ 231.40  +1.84  N231.38/231.42N  3x5                                                          
↑  At 16:00 d  Vol 48,211,904  O 229.90N  H 232.10D  L 229.40P  Val 11.153B                                 
[AAPL US Equity] ◀ 94) Back  95) Export  96) Settings                                    [   Vol Surface ]
APPLE INC   CIK 0000320193
[1) Valuation][2) Options][3) Vol Surface][4) Description][5) Financials][6) Ownership]
<tab body>
Enter runs · Esc clears, Esc again goes back · ...                       PORT › AAPL VAL › AAPL SURF 3.2
```
