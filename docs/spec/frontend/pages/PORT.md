# PORT: Portfolio Overview

## Chrome

- **Context:** `Portfolio USD`. **Function:** `Portfolio Overview`.
- **Subtitle:** `MAIN ACCOUNT · BASE CCY USD` (the account name comes from the API).
- **Strip:** the portfolio strip.
- **Tabs:** `1) Holdings 2) Stats 3) History 4) Checks` (tab number in the `tab` query; `PORT 2` opens Stats). Tabs 2-4 follow [FQ9](../open-questions.md#fq9)(b), as the group pie table and the NAV history table; the Stats tab's weights and risk share, and the Checks tab, are Proposed routes owned by #112.

## Panels

The layout has two columns: the left column grows (`flex: 999 1 700px`), and the right column is `flex: 1 1 300px`.

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `Holdings - Based on Ledger ▾` | left | `Group by class / currency / none`, `Show closed positions` |
| 2 | `Allocation by Class (%) ▾` | right | `By class / currency / group` (changes the header to `Allocation by Currency (%)` and so on) |
| 3 | `Holding Warnings ▾` | right | — |

## Tables

**Holdings.** Rows 11–39.

| Label | API field | Format | Align | Sort | Colour | Click |
|---|---|---|---|---|---|---|
| Security | `display_name` (prefixed `NN) `) | text | left | yes | label | `<TICKER>` (FX rows: `FX`; options: the underlying's `OPT`; bonds: `<ID> DES`) |
| Class | `asset_class` | text | right | yes | — | — |
| Qty | `qty` | `qty` | right | yes | — | — |
| Ccy | `currency` | text | right | yes | — | — |
| Last | `last` | `price` / `fxRate` | right | — | stale badge | — |
| Mkt Val USD | `mv_usd` | `money` | right | yes (default desc) | — | — |
| Day P&L | `day_pnl_pct` | `pctChg` | right | yes | sign | — |
| Tot P&L | `total_pnl_pct` | `pctChg` | right | yes | sign | — |
| FV Gap | `fv_gap_pct` | `pctChg` (options: `greek`; `n/a` for ETF, bond and FX) | right | yes | — | — |
| TP / SL | `tp`, `sl` | `price`; missing prints `—` | right | — | `text.message` if `near_sl` | `TRD` |

Footer row (not numbered): `Total`, then blank cells, the `mv_usd` total, and the day and total P&L in USD from the API (`totals`).

If `last` has flag `model_mark`, the cell shows the value with an `M` suffix and the tooltip `Model mark: <reason>`. If it has `quote_rejected`, the tooltip gives the rejection reason.

**Allocation.** Rows 41–49.

| Label | API field | Format | Align | Colour |
|---|---|---|---|---|
| Class | `bucket` | text | left | label |
| Curr | `current_pct` | `pct` 1 dp | right | — |
| Target | `target_pct` | `pct` 1 dp; no target prints `—` | right | — |
| Diff | `diff_pct` | signed `pct` | right | sign |

The mockup's table has no Diff column. The spec ([06](../../06-frontend.md#port-portfolio-overview)) lists one, so Diff is added as the fourth column.

**Holding Warnings.** A list, not a table. Each line is `message` from the API. Lines with severity `high` use `text.message`; others use `text.value`. The last line is the banner `Notifications paused (development)` in `text.muted`, shown while `notify_outbound_enabled` is false ([D21](../../01-decisions.md#d21)). Rows 51–59: each line links to its security.

## Charts

None in M3. The group pie is a table (Stats tab, `Group Weights`); the NAV history is a table (History tab) until a chart is approved.

## Keys

No page-local keys. Hints: `<TICKER> opens a holding · TRD books a trade · 11-39 open a row`.

## API

```text
GET /api/pf/summary        -> PortfolioSummary   (also feeds the strip)
GET /api/pf/holdings       -> {rows: Holding[], totals: {...}, as_of}
GET /api/pf/allocation?by=class|currency|group -> {rows: AllocRow[], as_of}
GET /api/pf/warnings       -> {rows: Warning[], notify_outbound_enabled: boolean}
```

Proposed shapes for [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112), which owns `/api/pf/*`. [#113](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/113) names `/api/pf/overview`; either the summary and holdings routes replace it, or it returns both.

```ts
PortfolioSummary { nav_usd: Val; day_pnl_usd: Val; day_pnl_pct: Val; total_pnl_usd: Val; cash_usd: Val;
                   positions: number; key_rates: {label: string; value: Val}[]; as_of: string }
Holding { id; display_name; instrument_id; asset_class; qty; currency; last: Val; mv_usd: Val;
          day_pnl_pct: Val; total_pnl_pct: Val; fv_gap_pct: Val; tp: Val|null; sl: Val|null; near_sl: boolean; link: string }
AllocRow { bucket; current_pct: Val; target_pct: Val|null; diff_pct: Val|null }
Warning  { id; instrument_id|null; severity: "high"|"info"; message: string; link: string|null }
```

`Holding.link` is the command string the row dispatches, chosen by the API from the asset class.

## States

- **Refresh:** every 60 s while visible. Any trade write invalidates the page's data.
- **Loading:** the panel headers show at once, and the bodies show `Loading…` after 300 ms.
- **Empty ledger:** Holdings shows `No positions · type TRD to book a trade`, Allocation shows `No allocation yet`, and Warnings shows only the paused banner.
- **Unavailable price:** the row stays. Last, Mkt Val and the P&L cells show `n/a` with the reason, and the totals footer shows `Total excludes N holdings without a price`.
- **Error:** see the shared state model.

## Replaces

The vanilla PORT page: holdings, the ledger dashboard, and the `/api/pf` reads. The STATS, history, checks and group pie views are listed under [FQ9](../open-questions.md#fq9)(b).

## Wireframe

```text
> PORT_                                                                                                    
PORT  USD  96,103  ↑ +412  +0.43%                                                                          
At 16:05 d  Tot P&L +7,958  Cash 4,120  Pos 7  EURUSD 1.0812  UST10 4.18%                                  
[Portfolio USD] ◀ 94) Back  95) Export  96) Settings                               [   Portfolio Overview ]
MAIN ACCOUNT · BASE CCY USD
┌Holdings - Based on Ledger ▾───────────────────────────────────────────────┐ ┌Allocation by Class (%) ▾──┐
│Security        Class   Qty  Ccy    Last  Mkt Val USD Day P&L Tot P&L FV Gap TP / SL│ │Class   Curr Target  Diff│
│11) AAPL        EQUITY  120  USD  231.40      27,768   +0.8%  +18.2%  -4.0% 260/205 │ │41) EQUITY 58.0 55.0 +3.0│
│12) MSFT        EQUITY   40  USD  448.10      17,924   -0.3%   +9.6%  +6.2%  —/400  │ │42) ETF    18.1 20.0 -1.9│
│...                                                                         │ └───────────────────────────┘
│Total                                       96,103    +412   +7,958         │ ┌Holding Warnings ▾─────────┐
└────────────────────────────────────────────────────────────────────────────┘ │51) SHOP within 2.1% of SL │
                                                                               │Notifications paused (dev) │
                                                                               └───────────────────────────┘
Enter runs · Esc clears, Esc again goes back · BACK goes back · a number opens that tab   PORT
```
