# Security tab 5: FA (Financials)

Opened by `<TICKER> FA` or `5`. The shell is in [SEC.md](SEC.md).

## Panels

The layout follows the mockup: the left column is `flex: 3 1 640px` and the right column is `flex: 2 1 320px`.

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `Financials · {Annual or Quarterly} · SEC {10-K or 10-Q} XBRL (us-gaap) ▾` | left | `Annual / Quarterly`, `Income / Balance / Cash flow / All`, `Years: 5 / 10` |
| 2 | `Ratios and Quality ▾` | right | — |
| 3 | `Ownership and Insiders (SEC 13F / Form 4) ▾` | right, under 2 | `Open OWN` (tab 6) |

The mockup's panel 3 is a five-row summary; the full detail is on OWN. Short interest belongs to FA ([06](../../06-frontend.md#tab-4-des-tab-5-fa-tab-6-own)), so its rows sit at the end of panel 3.

## Tables

**Financials.** Rows 11–93: statement lines, grouped by statement, with a non-numbered group header row (`Income statement`, `Balance sheet`, `Cash flow`).

| Label | API field | Format | Align | Click |
|---|---|---|---|---|
| `USD m` (the header names the unit and currency) | `lines[].label` | text | left | — |
| `FY22` … `FY26` (one column per period) | `lines[].cells[period]` | `millions`; EPS and per-share lines use `price` | right | each cell links to its filing and XBRL tag: it opens the SEC filing URL from `cells[].filing_url`, and the tooltip shows `us-gaap:Revenues · 10-K 2025-11-01 · accession 0000320193-25-000079` |

- The default lines are the mockup's: Revenue, Gross profit, Operating income (EBIT), Net income, D&A, Capex, Free cash flow, Cash + ST investments, Total debt, Diluted shares (m), and Dividends per share. `All` shows the full statements.
- A cell with no reported fact shows `n/a` with the reason (for example `not reported in this filing`). Derived lines such as free cash flow are computed by the API, which tags the cell `derived: CFO - Capex`, and link to both source facts.
- Cells flagged `conflict` show a `≠` marker, and the tooltip names both sources.

**Ratios and Quality.** Rows 31–39 (the mockup's ten rows are compressed to nine, because 40 belongs to the next panel):

| Row | Label | Format |
|---|---|---|
| 31 | Gross margin | `pct` |
| 32 | EBIT margin | `pct` |
| 33 | ROIC | `pct` |
| 34 | Net debt / EBITDA | `ratio` |
| 35 | FCF yield | `pct` |
| 36 | P/E (TTM) | `ratio` with `x` |
| 37 | EV / EBIT | `ratio` with `x` |
| 38 | Rev CAGR 3Y | `pct` |
| 39 | Piotroski F | integer `/9` |

The ▾ menu adds `Data flags`, which lists any data-quality flags for this name (the mockup shows `Data flags none` as a row).

**Ownership and Insiders.** Rows 41–49:

| Row | Label | Notes |
|---|---|---|
| 41 | % shares held by 13F filers | |
| 42 | # institutions | |
| 43 | Insider net buys 6M (Form 4) | |
| 44 | Short interest % float (FINRA) | `n/a` with reason until [#86](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/86) is decided |
| 45 | Days to cover | `n/a` with reason until [#86](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/86) is decided |

## Keys

`Q` toggles annual or quarterly. `S` cycles the statements (Income, Balance, Cash flow, All). Hints: `Q annual / quarterly · S statement · 11-93 open filing`.

## API

```text
GET /api/fa/{id}/statements?period=annual|quarterly&statements=all&years=5 -> {periods: string[], lines: Line[], unit, currency, form, as_of}
GET /api/fa/{id}/ratios        -> {rows: {key, label, value: Val, format}[], flags: Flag[], as_of}
GET /api/fa/{id}/ownership/summary -> {rows: {key, label, value: Val}[], as_of}
Line { key; label; statement: "income"|"balance"|"cashflow"; cells: Record<period, Val & {tag?: string; filing_url?: string; accession?: string; derived?: string}> }
```

These are proposed for [#216](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/216), built on [#83](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/83) (companyfacts), [#84](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/84) (13F), [#85](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/85) (Form 4) and [#86](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/86) (FINRA). Today's `/api/fundamentals/{ticker}` (v0.2.0) is the starting point.

## States

- **Refresh:** 1 h stale time. The data changes only with filings.
- **Non-US filer:** panel 1 shows `No SEC filings — manual input`, and panels 2 and 3 show `n/a` with that reason.
- **Missing SEC User-Agent** (the job is disabled): the panels show `Unavailable · SEC fetch disabled: SEC User-Agent not configured`, which is the health error.

## Replaces

The v0.2.0 statements and ratios panels on the stock page (`/api/fundamentals/{ticker}`) and the stock detail metrics (market cap, P/E, dividend yield).

## Wireframe

```text
<shell: AAPL US Equity · Financials · 5) active>
┌Financials · Annual · SEC 10-K XBRL (us-gaap) ▾──────────────────────────────┐ ┌Ratios and Quality ▾───────────┐
│USD m                          FY22      FY23      FY24      FY25      FY26  │ │31) Gross margin          [S]  │
│Income statement                                                             │ │32) EBIT margin           [S]  │
│11) Revenue                     [S]       [S]       [S]       [S]       [S]  │ │...                            │
│12) Gross profit                [S]       [S]       [S]       [S]       [S]  │ └───────────────────────────────┘
│...                                                                          │ ┌Ownership and Insiders (13F/4)▾┐
│Each cell links to its filing and XBRL tag.                                  │ │41) % held by 13F filers  [S]  │
└─────────────────────────────────────────────────────────────────────────────┘ │44) Short int % float   n/a    │
                                                                                └───────────────────────────────┘
```
