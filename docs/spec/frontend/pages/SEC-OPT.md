# Security tab 2: OPT (Options)

Opened by `<TICKER> OPT`, `2`, or `C` from SURF. The shell is in [SEC.md](SEC.md).

## Panels

| # | Panel header | ▾ extra items |
|---|---|---|
| 1 | `Chain {MM/DD/YY} ({N}d) - Model vs Market ▾` | `Expiry…` (list), `Calls / Puts / Both`, `Strikes: ±10 / ±20 / all`, `Model: European BS / American CRR` |
| 2 | `Model Inputs ▾` | — |
| 3 | `Model vs Market Summary ▾` | — |

The mockup shows panel 1 only. [06](../../06-frontend.md#tab-2-opt-options) adds panel 2 (rates and dividend inputs with provenance) and panel 3 (the model-versus-market summary). They sit in a right-hand column (`flex: 1 1 320px`) beside the chain (`flex: 3 1 640px`).

## Controls

An expiry selector row above the chain: a Selector (amber variant) labelled `Expiry 12/18/26 ▾`. Page-local `X` cycles to the next expiry and `Shift+X` (typed `XX`) to the previous one. The expiry is held in the URL (`?expiry=2026-12-18`).

## Tables

**Chain.** Rows 31–93, strikes ascending. Calls first, then puts. This matches the mockup, which lists `220C`, `230C`, `240C`, `230P`, `220P`.

| Label | API field | Format | Align | Sort | Colour | Click |
|---|---|---|---|---|---|---|
| Strike | `label` (`230C`) | text | left | — | label | opens the calculator on SURF prefilled with this contract (`<T> SURF` with `?calc=<contract>`) |
| Bid | `bid` | `price` | right | — | — | — |
| Ask | `ask` | `price` | right | — | — | — |
| Mid | `mid` | `price` | right | — | — | — |
| Model | `model` | `price` | right | — | — | — |
| IV | `iv` | `pct` 1 dp | right | — | `not_identified`: `n/a` with reason | — |
| Gap | `gap` (model − mid) | signed `price` | right | yes | sign | — |
| Delta | `delta` | `greek` 2 dp signed | right | — | — | — |
| Gamma | `gamma` | `greek` 3 dp | right | — | — | — |
| Theta | `theta` | `greek` 2 dp signed | right | — | — | — |
| Vega | `vega` | `greek` 2 dp | right | — | — | — |
| Quote | `quote_status` (`ok`, `rejected: <reason>`, `stale`) | text | right | — | rejected: `text.message` | — |

- The mockup has no Vega or Quote columns. [06](../../06-frontend.md#tab-2-opt-options) lists both, so they are added after Theta.
- A rejected quote keeps its row, with the Model value and `n/a` IV. The reason comes from the API's quote rule ([O11](../../01-decisions.md#o11) spread limit).

**Model Inputs.** Rows 11–19.

| Input | Value | Source | As of |
|---|---|---|---|
| `Spot`, `Forward (parity)`, `Rate (curve to expiry)`, `Dividends (discrete, to expiry)`, `Implied borrow`, `Days`, `Model` | per field | e.g. `UST curve FRED 12/05 interp 0.0329y` | date |

**Model vs Market Summary.** Rows 21–29: `Contracts priced`, `Quotes rejected`, `Median |gap|`, `Mean gap calls`, `Mean gap puts`, `Max |gap|`. All values come from the API.

## Keys

`X` next expiry, `XX` previous expiry, `C` puts/calls/both cycle, `0` resets to the nearest expiry. Hints: `X next expiry · C calls/puts · 3 vol surface · 31-93 contract`.

## API

```text
GET /api/options/{id}/expiries        -> {expiries: {date, days, listed: true}[], source, as_of}
GET /api/options/{id}/chain?expiry=&side=both&model=crr -> {rows: ChainRow[], inputs: InputRow[], summary: Val[], as_of, delayed: true}
```

These are proposed for the options API, built on [#104](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/104) (marks), [#105](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/105) (dividends), [#106](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/106) (forwards) and [#107](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/107) (de-Americanisation). No M2 issue owns the route yet, so **this needs a backend route issue** (added to M3 as "API: options chain and expiries routes").

The chain needs the yfinance terms decision ([#74](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/74)). Without an approved chain source, the panel shows `Unavailable · No approved option-chain source`.

## States

- **Refresh:** 60 s stale time, refetch every 5 min while visible. Quotes are delayed; the header says `delayed`.
- **No options listed:** `No listed options for AAPL`.
- **After hours:** values are shown with an `e` (end-of-day) as-of.

## Replaces

The options lab iframe (`frontend/static/options/`: market chain, price, IV solve and Greeks) and OPM's `/api/market` and `/api/quote` views.

## Wireframe

```text
<shell: AAPL US Equity · Options · 2) active>
Expiry [12/18/26 ▾]  (X next · XX prev)
┌Chain 12/18/26 (12d) - Model vs Market ▾─────────────────────────────────────────┐ ┌Model Inputs ▾─────────────┐
│Strike   Bid    Ask    Mid  Model    IV    Gap  Delta  Gamma  Theta  Vega  Quote │ │11) Spot     231.40 yf 16:00│
│31) 220C 13.10 13.35 13.23 13.05 24.1% -0.18  +0.71  0.019  -0.11  0.18   ok    │ │12) Forward  231.62 parity  │
│32) 230C  6.40  6.55  6.48  6.61 23.2% +0.13  +0.53  0.027  -0.13  0.21   ok    │ │13) Rate      4.31% UST 1M  │
│...                                                                              │ └────────────────────────────┘
└─────────────────────────────────────────────────────────────────────────────────┘ ┌Model vs Market Summary ▾───┐
                                                                                    │21) Contracts priced    48  │
                                                                                    └────────────────────────────┘
```
