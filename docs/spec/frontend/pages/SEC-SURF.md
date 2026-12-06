# Security tab 3: SURF (Vol Surface)

Opened by `<TICKER> SURF`, `3`, or `3.n`. The shell is in [SEC.md](SEC.md). Sub-tab numbering follows [O6](../../01-decisions.md#o6) and [FQ8](../open-questions.md#fq8), which is still open. Modelling follows [D19a](../../01-decisions.md#d19a). The 3D chart spec is in [charts.md](../charts.md#surf-3d-surface).

The default sub-tab is `3.2` (3D Surface), as the mockup opens it.

## Layout

```text
[sub-tabs 3.1 … 3.8]
[control row]
[main panel (flex 3 1 560px)]                 [side column (flex 2 1 380px)]
[Volatility Rich / Cheap (flex 3 1 560px)]    [Option Calculator (flex 2 1 380px)]
```

- The **main panel** and the **side column** change with the sub-tab (table below).
- The **bottom row** (Rich/Cheap, Calculator and the options-flow note) is the same on every sub-tab, as [D19a](../../01-decisions.md#d19a) requires ("further panels").

## Sub-tabs

| Sub-tab | Main panel header | Side column |
|---|---|---|
| `3.1) Vol Table` | `Vol Table · {axis} x {tenor mode} · {fit model} ▾`: Heatmap table, rows are tenors or expiries, columns are moneyness or delta, every cell shows the IV value | Term Structure · ATM; Implied vs Realized |
| `3.2) 3D Surface` | `3D Surface · {axis} x {tenor mode} · {fit model}, quotes as dots ▾` | Term Structure · ATM; Implied vs Realized |
| `3.3) Smile` | `Smile · {expiry or tenor} ▾`: LineChart, IV against the x axis, for the chosen term plus up to 3 comparison terms; quote dots | `Smile Table ▾`: x label, IV per term, quote IV |
| `3.4) Term` | `Term Structure · {x point} ▾` (large): Curve, ATM IV (or the chosen moneyness or delta) by tenor | Implied vs Realized; `Expected Move ▾` (per expiry, from the API) |
| `3.5) Skew` | `Skew History · 25D RR and BF · Lookback 1Y ▾`: LineChart | `Skew Now ▾`: per tenor, 25D RR, 25D BF, 10D RR |
| `3.6) Forwards` | `Forwards by Expiry · Put-Call Parity ▾`: table | `Forward Inputs ▾`: method, strikes used, residual threshold |
| `3.7) Dividends` | `Dividends · Discrete Schedule vs Implied ▾`: table | `Dividend Sources ▾`: history, announced, projected |
| `3.8) Prices` | `Contract Prices · {expiry} ▾`: table | `Early-Exercise Premium ▾`: summary per expiry |

## Control row

From left to right, as in the mockup:

| Control | Component | Values | Key | URL |
|---|---|---|---|---|
| Axis | Selector, amber: `Moneyness ▾` / `Delta ▾` | `mny`, `delta` | `M` | `axis` |
| Expiries | Selector, plain: `○ Listed Exp  ● Tenors` | `listed`, `tenors` | `E` | `exp` |
| `☐ Local Vol` | Toggle (disabled unless the fit is arbitrage-free) | on, off | — | `lv` |
| `☐ Strikes` | Toggle: shows strike labels on dots and in tables | on, off | — | `strikes` |
| `☑ Match Scales` | Toggle (default on) | on, off | — | `match` |
| Header values | text: `IV30 23.6%  IV rank 41  IV pctl 47` | from the API; `warming up` until 1Y of history exists | — | — |
| Source | text, e.g. `Source yfinance chain` | — | — | — |
| Side | Selector, plain: `Bid / Mid / Ask` | `bid`, `mid`, `ask` | — | `side` |
| Date | Selector: `Live ▾` or a stored date | `live` or `YYYY-MM-DD` | `T` opens the list | `asof` |
| As of | text, e.g. `As of 12/06/26 16:15` | — | — | — |

[D19a](../../01-decisions.md#d19a) lists Source in the control row; the mockup omits it. It goes between the header values and Side.

## Side panels

**Term Structure · ATM ▾.** ▾ items: `At moneyness…`, `At delta…`.

- Readout line: `Structure Contango` or `Backwardation`, `3M/30D 1.06`, `Spread +1.4 pts`. All three values come from the API.
- Chart: Curve, ATM IV by tenor, in `chart.s4`.
- Table, rows not numbered (as in the mockup):

  | Label | API field | Format |
  |---|---|---|
  | Tenor | `term[].tenor` | text |
  | IV % | `term[].iv` | `pct` 2 dp |
  | Smile ({axis}) 3M | `smile[].x_label` | text, `text.label`, left |
  | IV % | `smile[].iv` | `pct` 2 dp |

**Implied vs Realized · Lookback 1Y ▾.** ▾ items: `Lookback 3M / 6M / 1Y / 2Y`.

- Table, rows 51–55. Columns: Measure | Current | As of. Measures: `IV 30d ATM`, `IV 90d ATM`, `HV 20`, `IV30 - HV20`, `IV30 / IV90`. Formats: `pct`, `pct`, `pct`, `pts`, `ratio`.
- Chart: LineChart with IV30 (`chart.s1`) and HV20 (`chart.s3`).
- A note that always shows: `history starts at first stored snapshot`.

## Bottom row

**Volatility Rich / Cheap · Universe Holdings + Watchlist ▾.** Rows 61–69, with `MORE` beyond that. ▾ items: `Universe: holdings + watchlist / holdings / watchlist`, `Sort by…`.

| Label | API field | Format | Align | Sort | Colour | Click |
|---|---|---|---|---|---|---|
| Symbol | `ticker` | text | left | yes | label | `<T> SURF` |
| IV30 | `iv30` | `pct` | right | yes | — | — |
| IVR | `iv_rank` | integer | right | yes | — | — |
| IVP | `iv_pctl` | integer | right | yes | — | — |
| Rich/Cheap | `verdict` (`Rich`, `Fair`, `Cheap`) | text | right | yes | flag: Rich down, Cheap up | — |
| 30-90 | `term_30_90` | `pts` | right | yes | — | — |
| 25D Skew | `skew_25d` | `pts` | right | yes | — | — |
| HV20 | `hv20` | `pct` | right | yes | — | — |
| IV/HV | `iv_hv` | `ratio` | right | yes | — | — |

The same component, with a different universe and no row limit, is the VOLS page ([VOLS.md](VOLS.md)).

**Option Calculator · European BS / American CRR ▾.** ▾ items: `European BS`, `American CRR`, `Reset to hover point`.

- Rows 71–78 are inputs, shown as FormFields inside the table: `Type` (Call/Put), `Model`, `Spot`, `Strike`, `Days`, `Vol` (%), `Rate` (%, prefilled from the curve at expiry, source shown in the unit cell), `Dividends` (`discrete schedule (N to expiry)` by default, with `yield %` as an alternative).
- Rows 79–84 are outputs: `Model price`, `Delta`, `Gamma`, `Theta` (per day), `Vega` (per vol pt), `Rho` (per rate pt). The third column holds the unit (`per unit`, `per day`).
- Outputs come from `POST /api/options/price`, an open calculator POST ([02](../../02-architecture.md#security-model)) that does not need the token. The browser computes nothing.
- The inputs are prefilled from the hover point on 3.2 (`Reset to hover point`) or from a chain row click on OPT (`?calc=`).
- A debounced recalculation runs 300 ms after the last edit.

**Options flow note.** Under the calculator, in `text.muted`: `Options flow (sweeps, blocks) needs paid trade prints: not available on free data.` This is an UnavailableState with the `not_free` variant, not a panel.

## Main-panel tables (3.6, 3.7, 3.8)

**3.6 Forwards.** Rows 11–39.

| Label | API field | Format |
|---|---|---|
| Expiry | `expiry` | `MM/DD/YY` (label) |
| Days | `days` | integer |
| Forward | `forward` | `price` |
| Spot | `spot` | `price` |
| Parity residual | `residual` | `price` 4 dp |
| Strikes used | `strikes_used` | e.g. `225-235 (5)` |
| Rate | `rate` | `pct` 2 dp, with source in the tooltip |
| Implied div | `implied_div` | `price` |
| Implied borrow | `implied_borrow` | `pct` signed; `HTB` flag when the API marks the name hard to borrow |

**3.7 Dividends.** Rows 11–39.

| Label | API field | Format |
|---|---|---|
| Ex-date | `ex_date` | date |
| Amount | `amount` | `price` 4 dp |
| Status | `status` (`announced`, `projected`) | text; `projected` flag in `text.warning` |
| Source | `source` | muted |
| Implied (from forwards) | `implied` | `price` 4 dp |
| Gap | `gap` | signed; `gap` flag when beyond the API's tolerance |

**3.8 Prices.** Rows 11–93, for the expiry selected with `X`, as on OPT.

| Label | API field | Format |
|---|---|---|
| Contract | `label` | text |
| Mid | `mid` | `price` |
| American (CRR) | `american` | `price` |
| European equiv. | `european` | `price` |
| Early-exercise premium | `eep` | `price` 4 dp |
| De-Am IV | `iv_euro` | `pct` |
| Quote | `quote_status` | text |

## Keys

Page-local keys. KeyHints sit under the main panel, as in the mockup.

| Key | Does | Notes |
|---|---|---|
| `C` | Open the chain: `<T> OPT` with the current expiry | |
| `P` | Open `3.8` Prices | |
| `M` | Toggle the axis, moneyness or delta | URL replace, no history entry |
| `E` | Toggle listed expiries or tenors | URL replace |
| `0` | Reset the view: 3D camera, zoom, hover point back to 3M ATM | |
| `T` | Open the stored-dates list (the Date selector) | |
| `X` / `XX` | Next or previous expiry (3.3 and 3.8) | |

Hints line: `C chain · P price · M moneyness / delta · E listed / tenors · 0 reset view · T stored dates`.

## API

```text
GET  /api/surface/{id}?axis=&exp=&side=&asof=      -> SurfaceGrid (charts.md) + header {iv30, iv_rank, iv_pctl, source, as_of}
GET  /api/surface/{id}/term?x=atm&asof=            -> {term: {tenor, years, iv: Val}[], smile: {x_label, iv: Val}[], structure, ratio_3m_30d, spread_pts}
GET  /api/surface/{id}/ivhv?lookback=1Y            -> {measures: Val[], series: {iv30: [d, v][], hv20: [d, v][]}}
GET  /api/surface/{id}/smile?terms=3M,1M,6M&axis=  -> {terms: {label, points: {x_label, iv: Val, quote_iv?: Val}[]}[]}
GET  /api/surface/{id}/skew?lookback=1Y            -> {now: {tenor, rr25, bf25, rr10}[], series: {rr25: [d,v][], bf25: [d,v][]}}
GET  /api/surface/{id}/forwards?asof=              -> {rows: ForwardRow[]}
GET  /api/surface/{id}/dividends                   -> {rows: DivRow[]}
GET  /api/surface/{id}/prices?expiry=              -> {rows: PriceRow[]}
GET  /api/surface/{id}/expected-move               -> {rows: {expiry, move_pct: Val, move_abs: Val}[]}
GET  /api/surface/{id}/dates                       -> {dates: string[]}   (stored snapshots)
GET  /api/surface/richcheap?universe=holdings,watchlist -> {rows: RichCheapRow[], as_of}
POST /api/options/price  body {type, model, spot, strike, days, vol, rate, dividends|div_yield} -> {price, delta, gamma, theta, vega, rho} (Val each)
```

All routes are **proposed** for a new backend issue, "API: surface, term, skew, forwards, dividends, prices and rich/cheap routes", built on [#109](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/109) (grid and metrics), [#108](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/108) (fit), [#106](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/106) (forwards), [#105](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/105) (dividends) and [#107](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/107) (de-Americanisation). `POST /api/options/price` exists today (the options lab); it is extended with discrete dividends.

## States

- **Refresh:**
  - `asof=live`: 60 s stale time, refetched when the user returns to the tab.
  - Stored dates: they never change, so they are cached for the session.
- **No snapshot stored:** main panel `Unavailable · No chain snapshot stored yet · first snapshot after 16:45`. The side and bottom panels render independently.
- **IV rank under 1Y of history:** `IV rank warming up (37 of 252 days)`.
- **Fit not arbitrage-free:** a Banner `Fit failed arbitrage checks; showing raw interpolation` (the [D19a.2](../../01-decisions.md#d19a2) fallback). Local Vol is disabled.
- **No WebGL:** see [charts.md](../charts.md#surf-3d-surface).

## Replaces

The options lab `Volatility surface` view (`/api/options/surface`), OPM's surface, smile and diagnostic pages, and the options lab pricing and IV solve calculator.

## Wireframe (3.2)

```text
<shell: AAPL US Equity · Vol Surface · 3) active>
[3.1) Vol Table][3.2) 3D Surface][3.3) Smile][3.4) Term][3.5) Skew][3.6) Forwards][3.7) Dividends][3.8) Prices]
[Moneyness ▾] ○ Listed Exp ● Tenors  ☐ Local Vol ☐ Strikes ☑ Match Scales  IV30 23.6% IV rank 41 IV pctl 47
                                                    Source yfinance chain   Side Mid  Date Live ▾  As of 12/06/26 16:15
┌3D Surface · Moneyness x Tenor · SVI fit, quotes as dots ▾──────────┐ ┌Term Structure · ATM ▾──────────────────┐
│                        ▁▂▃▄▅  ■ 50%                                │ │Structure Contango 3M/30D 1.06 Spread +1.4│
│               ▂▃▄▅▆▇█▇▆▅   ■ 44%       ATM ━━━━                    │ │  ╲___———‾‾‾                             │
│        ▃▄▅▆▇██▇▆▅▄▃  ·  ·  ■ 38%   ◯ 3M ATM 23.9%                  │ │Tenor IV %  Smile (Moneyness) 3M  IV %    │
│  80%  90% 100% 110% 120%     1M 3M 6M 1Y 18M [2.3Y shaded]         │ └─────────────────────────────────────────┘
│Shaded beyond last listed expiry = extrapolated                     │ ┌Implied vs Realized · Lookback 1Y ▾──────┐
│C chain  P price  M moneyness / delta  E listed / tenors  0 reset  T│ │51) IV 30d ATM  23.6%  12/05 close        │
└────────────────────────────────────────────────────────────────────┘ └─────────────────────────────────────────┘
┌Volatility Rich / Cheap · Universe Holdings + Watchlist ▾──────────┐ ┌Option Calculator · European BS / ... ▾──┐
│Symbol IV30 IVR IVP Rich/Cheap 30-90 25D Skew HV20 IV/HV           │ │71) Type   Call                           │
│61) AAPL 23.6% 41 47 Fair -1.4 +2.1 21.9% 1.08                     │ │79) Model price 3.0211 per unit           │
└───────────────────────────────────────────────────────────────────┘ │Options flow … not available on free data │
                                                                      └──────────────────────────────────────────┘
```
