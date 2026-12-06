# PRED: Prediction Markets

## Chrome

- **Context:** `Markets`. **Function:** `Prediction Markets`.
- **Subtitle:** `KALSHI + POLYMARKET · READ ONLY`. The subtitle names only the venues that are approved and live.
- **Strip:** the portfolio strip.

## Panels

| # | Panel header | ▾ extra items |
|---|---|---|
| 1 | `Prediction Markets · Economics and Policy · {venues} ▾` | `Category: all / Fed / inflation / labour / growth / rates / FX / equities`, `Venue: all / Kalshi / Polymarket`, `Closing within: 1W / 1M / all` |

## Tables

**Markets.** Rows 11–93, with `MORE` beyond that.

| Label | API field | Format | Align | Sort | Colour | Click |
|---|---|---|---|---|---|---|
| Market | `question` | text (truncated to 60 characters; the full text is in the tooltip) | left | yes | label | opens a row detail popover: rules, resolution source and a venue link (new tab) |
| Venue | `venue` | text | right | yes | — | — |
| Yes % | `yes_pct` | `prob` | right | yes | — | — |
| 24h Chg | `chg_24h_pts` | `pts` | right | yes | sign | — |
| Volume | `volume_usd` | `moneyAbbr` with `$` | right | yes | — | — |
| Closes | `close_date` | `MM/DD/YY` | right | yes (default asc) | — | — |
| Linked To | `linked_code` (`WIRP`, `ECO`, `RATES`, `FX`, `PORT`) | text | right | yes | label | dispatches the code |

The footnote (from the mockup) reads `Read-only public market data. No trading.`

## Keys

`F` (Fed), `I` (inflation) and `A` (all) set the category. Hints: `F/I/A category · WIRP Fed path · 11-93 market detail`.

## API

```text
GET /api/pred/markets?category=&venue=&closing_within=&limit=&cursor= -> {rows: MarketRow[], next, venues_status, as_of}
MarketRow { id; venue: "Kalshi"|"Polymarket"; question; yes_pct: Val; chg_24h_pts: Val; volume_usd: Val; close_date; linked_code: string|null; url; rules?: string }
```

These are proposed for [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112), with data from [#87](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/87) and [#88](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/88). The API assigns `linked_code` from its market registry, never the browser.

## States

- **Refresh:** 60 s stale time, and every 5 min while visible.
- **A venue unavailable or unapproved** ([#203](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/203), [#88](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/88)): a Banner `Polymarket unavailable: <reason>`, and only the other venue's rows are shown.
- **Empty:** `No markets match these filters`.

## Replaces

Nothing: this is a new page.

## Wireframe

```text
[Markets] ◀ 94) Back  95) Export  96) Settings                                    [ Prediction Markets ]
KALSHI + POLYMARKET · READ ONLY
┌Prediction Markets · Economics and Policy · Kalshi + Polymarket ▾────────────────────────────────────────┐
│Market                                   Venue       Yes %  24h Chg  Volume   Closes    Linked To        │
│11) Fed cuts at the Jan 2027 FOMC?       Kalshi        17%     -2.0   $[S]    01/27/27  WIRP             │
│12) US CPI YoY above 3.0% for Dec?       Kalshi        [S]      [S]   $[S]    01/13/27  ECO              │
│Read-only public market data. No trading.                                                                │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```
