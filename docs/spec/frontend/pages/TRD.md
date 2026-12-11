# TRD: Trades and Orders

## Chrome

- **Context:** `Portfolio USD`. **Function:** `Trades and Orders`.
- **Subtitle:** `MANUAL ENTRY · TP / SL WARNINGS PAUSED` while `notify_outbound_enabled` is false, otherwise `MANUAL ENTRY · TP / SL WARNINGS ON`.
- **Strip:** the portfolio strip.

## Panels

| # | Panel header | ▾ extra items |
|---|---|---|
| 1 | `New Trade ▾` | `Clear form` |
| 2 | `Trades and Orders ▾` | `Show: all / open orders / trades only`, `Date range…` |

## New Trade form

Numbered fields follow the mockup. A digit typed on this page focuses that field (commands.md, rule 2).

| N | Label | Field (POST body) | Input | Default | Notes |
|---|---|---|---|---|---|
| 1 | Side | `side` | select BUY/SELL | BUY | |
| 2 | Security | `instrument` | text; resolved on blur through `/api/instruments/resolve` | — | The resolved name shows under the field (`Microsoft Corp · NASDAQ · USD`). An ambiguous match shows choices |
| 3 | Qty | `qty` | decimal string | — | |
| 4 | Price | `price` | decimal string | empty | Required: the server never fills a back-dated price with today's close (assessment #13). The hint shows the last close from the quote API, for reference only |
| 5 | Take Profit | `tp` | decimal string | empty | Optional |
| 6 | Stop Loss | `sl` | decimal string | empty | Optional |
| 7 | **Book** (button) | — | — | — | Typing `7` or clicking submits |

A second line of unnumbered fields, reached with Tab:

| Label | Field | Default | Notes |
|---|---|---|---|
| Account | `account_id` | the only account, or the last used | |
| Trade date | `trade_date` | today (America/Toronto) | |
| Ccy | `currency` | the instrument's currency | |
| FX to USD | `fx_usd` | prefilled from `GET /api/fx/rate?ccy=&date=` | Editable. The hint shows the source and date (`FRED DEXCAUS 2026-12-04`). If the API flags `fx_missing`, the hint shows that flag |
| Fees | `fees` | `0` | |

- **Submit:** `POST /api/trades` with an `Idempotency-Key` header. The button reads `Booking…` while the request is in flight.
- **Success:** toast and message `Trade <id> booked`. The form clears except Account and Side. The `pf` and `trades` queries are invalidated.
- **Errors:** field errors from the server appear under each field.
- **401:** message `Read only: set the write token with 96 (Settings)`, and the form keeps its values.

## Tables

**Trades and Orders.** Rows 11–93, newest first. Over 83 rows, the table pages with `MORE` and the rows renumber per page.

| Label | API field | Format | Align | Sort | Colour | Click |
|---|---|---|---|---|---|---|
| Date | `trade_date` | `YYYY-MM-DD` | left | yes (default desc) | label | opens the row detail popover |
| Side | `side` | text | right | yes | — | — |
| Security | `display_name` | text | right | yes | — | `<TICKER>` |
| Qty | `qty` | `qty` | right | — | — | — |
| Price | `price` | `price` | right | — | — | — |
| Ccy | `currency` | text | right | — | — | — |
| FX to USD | `fx_usd` | `fxRate` | right | — | `fx_missing` flag | — |
| USD Value | `value_usd` | `money` 2 dp | right | yes | — | — |
| Status | `status` (`filled`, `closed`, `open TP x SL y`, `tp_hit`, `sl_hit`, `reversed`) | text | right | yes | `tp_hit` up, `sl_hit` down, always as a word | — |

The mockup has no USD Value column. [06](../../06-frontend.md#trd-trades-and-orders) lists it, so it goes after FX to USD.

**Row detail popover** (Enter or click on Date):
- trade id, fees, source and created-at;
- `Reverse` (a correction: `POST /api/trades/{id}/reverse`, which needs confirmation by typing `Y`);
- `Edit TP/SL` (`PUT /api/orders/{id}`).

## Charts

None.

## Keys

`1`–`7` focus the form fields or book. `MORE` loads more rows. Hints: `1-6 fields · 7 books · 11-93 open a trade`.

## API

```text
POST /api/trades                 body TradeIn  -> TradeOut | 422 {detail: {fields}}
POST /api/trades/{id}/reverse    -> TradeOut
GET  /api/trades?limit=&before=&kind=all|orders|trades -> {rows: TradeRow[], next: string|null}
PUT  /api/orders/{id}            body {tp, sl} -> OrderOut
POST /api/trades/preview         body TradeIn  -> position and cash before/after (writes nothing)
GET  /api/fx/rate?ccy=CAD&date=2026-12-04 -> Val<string> (stored rate for that exact date; unavailable with fx_missing when none, no fallback)
GET  /api/instruments/resolve?q=MSFT -> {matches: Instrument[]}
```

Implementation notes (phase 1-3 of the entry form): booking accepts `fx_usd`. Without it the stored rate for the trade date fills `fx_to_usd`, and `fx_source` records the source and date. An override records `manual override <date>`. Booking refuses instrument kinds the form does not support (422 `unsupported_kind`). Metals have no kind in `ref.instruments` yet, so they cannot be booked.

These are proposed for [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112) (trades, instruments and FX rate). [#102](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/102) supplies the orders and TP/SL. Both must accept `Idempotency-Key`.

```ts
TradeIn  { account_id; instrument; side: "BUY"|"SELL"; qty: string; price: string; currency: string;
           fx_usd: string; trade_date: string; fees: string; tp?: string; sl?: string }
TradeRow { id; trade_date; side; display_name; instrument_id; qty; price; currency; fx_usd: Val; value_usd: Val; status; order_id|null }
```

## States

- **Refresh:** the table refetches on mount and after each write. No polling.
- **Empty:** `No trades yet · fill the form above and press 7`.
- **Read-only** (tunnel without a token): the form renders, Book is `disabled`, and a banner reads `Read only: write token needed for changes`.

## Replaces

The vanilla PORT trade ledger (read-only view), the BUY/SELL controls on the holdings rows, and `portfolio.js` writes.

## Wireframe

```text
PORT  USD  96,103  ↑ +412  +0.43% / At 16:05 d  Tot P&L +7,958  Cash 4,120 ...
[Portfolio USD] ◀ 94) Back  95) Export  96) Settings                               [    Trades and Orders ]
MANUAL ENTRY · TP / SL WARNINGS PAUSED
┌New Trade ▾───────────────────────────────────────────────────────────────────────────────────────────────┐
│1) Side   2) Security  3) Qty  4) Price    5) Take Profit  6) Stop Loss   [7) Book]                       │
│[BUY ▾]   [MSFT    ]   [10  ]  [       ]   [          ]    [         ]                                    │
│Microsoft Corp · NASDAQ · USD     last close 448.10 (12/05, reference only)                               │
│Account [MAIN ▾]  Trade date [2026-12-06]  Ccy [USD]  FX to USD [1.0000] FRED · 12/05   Fees [0]          │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────┘
┌Trades and Orders ▾───────────────────────────────────────────────────────────────────────────────────────┐
│Date            Side  Security           Qty    Price  Ccy  FX to USD  USD Value  Status                  │
│11) 2026-12-04  BUY   MSFT                40   445.20  USD     1.0000  17,808.00  filled                  │
│12) 2026-12-02  BUY   SHOP               150   104.30  CAD     0.7140  11,170.53  filled                  │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## Modernization (proposed, owner answers 2026-12-11)

Status: **draft for review.** Two items change binding rules. They are marked **DECISION NEEDED** and do not take effect until recorded in [01-decisions.md](../../01-decisions.md).

### Scope
- Entry form, trades table, and a position view (cost basis, realised and unrealised P&L per lot).
- Trades are editable. Every change is kept in an **integrity log** that is internal and not shown on the page.
- Trade types: buy and sell. No short sales and no buy-to-cover.
- Asset classes: equities, ETFs, bonds, FX pairs, cash, metals, and options (all in scope now).
- Multiple accounts. The form picks the account and shows which one it chose.
- The form stays open after each booking, for several entries in a row.
- A preview shows the portfolio effect before booking: position size, cost basis, and cash.

### Entry form
- The FX rate autofills from the FRED source for the trade date and can be overwritten. The hint shows the source and date.
- Price is required. The server never fills a back-dated price.
- Asset-class fields appear by class. Options show contract, strike, expiry, right, and premium. Bonds show the bond terms that the instrument already stores. Metals and cash need only quantity and currency.

### TP and SL (approved, D52)
TP and SL exist inside the terminal and **modify the portfolio**. There is no broker linkage. A hit closes the paper position at the level and writes an integrity-log row.

### Integrity log
- Each booking, edit, reversal and TP/SL close writes a row: who or what, the time, the before and after values, and the reason.
- Rows are append-only. A correction is a new row.
- Shown on the trade detail popover as a count and the last change only.

### Table
- Columns as today, plus the asset class and account.
- Sort and filter by account, asset class, and status.
- TP and SL appear as child rows under their trade.

### Decided (owner, 2026-12-11)
- **TP and SL use intraday prices.** A level is checked against stored intraday quotes, not end-of-day closes. The hit time is the quote time.
- **Quotes become tracked for every security in PORT.** A holding or open trade keeps a quote history. The quote feed is recorded with its source and time, like other stored data.

### Options (owner answers 2026-12-11; standard conventions)
- **Contract:** underlying, right (call or put), strike, expiry, style (American for equity options, European for index options), multiplier 100 for equity options.
- **Premium:** recorded per share. Cash flow is premium x multiplier x contracts. Stored in the trade, not as a separate value.
- **Fees:** charged per contract. Default 0.65 per contract, editable on each booking. Paper only.
- **Settlement:** equity options are physically settled; index options are cash-settled.
- **Expired out of the money:** closes at zero on expiry, automatically. One integrity-log row is written.
- **Expired in the money:** flagged as "expired ITM, exercise or assignment to book" on the position. The owner books the exercise (a trade at the strike, 100 shares per contract, cash debited). If it is still not booked by the next business day, the terminal books automatic exercise under the standard rule (in the money by 0.01 or more) and writes a log row marked `auto`.
- **Cash-settled index options at expiry:** cash equal to intrinsic value x multiplier x contracts is credited automatically, with a log row.
- **Integrity log:** every option booking, exercise, expiry and automatic close writes a row.
- **Open for review:** the 0.01 auto-exercise threshold and the next-business-day rule are the standard defaults; say if you want a different threshold.
