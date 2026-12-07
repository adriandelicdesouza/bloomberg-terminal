# GIS relevance for the portfolio (research, #111 / D7b)

Status: research report. No feature work. Decision basis: [D42](../spec/01-decisions.md#d42)
(company location = SEC business address plus manual extra locations).

Evaluated on 2026-12-07 against the live geospatial-intelligence (GIS) service on
`http://127.0.0.1:8093` (reached through `packages/geo`, read-only GET calls only), and
against the GIS source docs embedded in `packages/geo` (recorded fixtures, which are
not live captures). Holdings were read from the terminal's `portfolio_v2.json` (read only).
Only tickers appear here; no position values.

Reproduce: `GEO_BASE_URL=http://127.0.0.1:8093 .venv/bin/python scripts/research/gis_relevance.py --portfolio <portfolio_v2.json>`

## Inputs

- **Holdings:** 30 open equity positions (net of buys and sells). Tickers: BBD.B, BLK, BX, C,
  CEG, COST, CTRE, CVS, CVX, ESS, F, FSLR, GE, GM, HD, LOW, MAA, META, MRNA, NFLX, NVDA, O,
  PG, RTX, RY, TJX, TTWO, V, WFC, WMT. There are no bonds or municipal securities in
  `portfolio_v2.json`.
- **Company locations (D42):** not yet resolved. `packages/data/.../adapters/sec.py`
  reads `addresses.business` but keeps only the country code (`Submission.country`). It drops
  street, city, state and ZIP. Resolving a holding to a county therefore needs a parser change
  and a stored address before any GIS join. Manual extra locations are not yet modelled.
- **Returns:** `terminal.db` `price_cache` holds one snapshot per ticker (price, P/E, market
  cap), not a return history. No equity-price history adapter exists in `packages/data`.

## GIS service: what is live

| Item | Verified result |
|---|---|
| `/api/health` | 200, `status: ok`, version 0.1.0, 3,144 counties, 84,121 tracts. `values_estimated: true`, so treat values as estimates. |
| `/api/layers` | 285 layers in 30+ categories. Real categories: Hazards (2), Economy (9), Crime (18), Weather (8), FRED time series (8), Scores (24), County type (13). |
| Live events status | Four sources, all not stale: wildfire (900 s refresh), USGS quake, NWS alert and NY511 event (300 s each). Each shows 1 failure in the last 24 h, except wildfire (0). |
| `/api/news/county/{geoid}` | 200. Returns items with topic tags (for example `weather`, `crime`). Items link to news.google.com RSS entries. |
| `/api/commute/{geoid}` | 200, county centroid lat/lon plus commute flows. |
| `/api/correlate` | 200 with bare ids (`fred_unemployment` vs `fred_pcpi`: n=3076, r=-0.24). |

## Findings on the GIS contract

1. **Indicator id mismatch.** `/api/layers` lists ids with an `ind-` prefix
   (`ind-median_hh_income`). `/api/breaks`, `/api/periods`, `/api/series` and `/api/correlate`
   only accept the bare id (`median_hh_income`). Prefixed ids return 404 `unknown indicator`.
   The client must strip the prefix, or the GIS side must accept both.
2. **Recorded fixtures do not match the live layers shape.** `recorded_responses.json` shows
   `layers` as `{"categories": {...}}`. Live returns `{"levels": [...], "layers": [...]}`.
   `packages/geo` tests therefore pass against a shape the service no longer returns. Refresh
   the fixtures from a live capture (the fixture header already asks for this).
3. **`live-events` filter.** `types=earthquake` returns 400. The accepted type names need to be
   checked against the GIS source before the client uses them.

## Per-link evaluation

### 1. Hazards near holdings

- **Data available:** live wildfire perimeters, earthquakes (7 days), NWS alerts, NY511 events, with
  point coordinates and a bbox filter. No static hazard layers (flood, hurricane, heat) are in the
  layer list.
- **Signal quality:** good for facility or operational exposure if HQ coordinates are known. Weak
  for equity returns. A headquarters county rarely drives a multinational's returns, and the
  events are short-lived.
- **Effort:** low to medium. Needs D42 HQ resolution first (see Inputs), then a bbox or radius query.
- **Recommendation:** defer until D42 HQ addresses are stored. Then show a "nearby live hazards"
  panel on the GEO page for each holding's HQ, with the caveat that HQ is not operations.

### 2. Regional economics on ECO

- **Data available:** FRED state and county series (unemployment, PCPI, HPI, population, real GDP,
  median household income, poverty, homeownership). ACS economy indicators (income, poverty, SNAP,
  labour-force participation). CBP establishments, employment and payroll. Verified FRED county
  `fred_unemployment` has periods to 2026-09; `fred_pcpi` to 2024-01.
- **Signal quality:** moderate for macro context. Lags are months to years for ACS and FRED
  county series. It describes where the HQ economy is, not the revenue base.
- **Effort:** low. Read-only panel on ECO, using `series` and `feature` calls already in the client.
- **Recommendation:** implement as a context panel on ECO when the ECO work lands. Do not use it as a
  return signal.

### 3. County risk for municipal bonds

- **Data available:** no municipal holdings in `portfolio_v2.json`. The GIS has no fiscal indicators
  (tax base, debt, pension funding, budget). Proxies only: unemployment, poverty, population trend,
  crime, and the county vulnerability scores (`score_*_vul`, pctl).
- **Signal quality:** unknown, and not testable without muni holdings. Proxy scores are
  composites with undocumented weights, not credit ratings.
- **Effort:** medium to high. A real muni signal needs a fiscal source (issuer financials or
  EMMA-type data). That source has not been checked for free access and terms, so none is assumed here.
- **Recommendation:** defer. Revisit only when municipal bonds enter the portfolio, and open a
  separate issue to check a fiscal data source against the free-data rule.

### 4. Correlate against returns

- **Data available:** GIS `correlate` correlates two county indicators across counties (cross-sectional).
  It takes no returns series. Stock return history is not stored (only one `price_cache` snapshot).
- **Signal quality:** the GIS endpoint cannot answer the question. A test would need a county
  exposure per holding (D42 HQ), a returns history per ticker (no adapter yet), and a pre-registered
  method. No such test was run here, and no result is claimed.
- **Effort:** medium to high. Needs a price-history adapter (free terms to verify), the HQ join,
  and a statistical design with the usual no-lookahead rules.
- **Recommendation:** do not wire GIS correlate to returns. If Adrian wants this, open a research
  issue with a pre-registered method after D42 HQ and a price-history source exist.

### 5. Local news

- **Data available:** per-county news endpoint with topic tags, sourced from Google News RSS.
  Verified: items returned for LA County (topics `weather` and `crime`).
- **Signal quality:** low for investment decisions. Items are headline-level, tagged by county
  match, and carry no sentiment or relevance score.
- **Effort:** low to build a panel. The source's terms for automated use of Google News RSS are not
  verified here. CLAUDE.md requires that check before any adapter relies on it. The existing
  `packages/data` news adapters (GDELT, Yahoo RSS) are not county-specific.
- **Recommendation:** optional, low priority. Keep as a GEO panel behind the "GIS unavailable"
  fallback. Verify the upstream terms first.

## Summary

| Link | Data available | Signal | Effort | Recommendation |
|---|---|---|---|---|
| Hazards near holdings | Live hazards, point + bbox | Good for facility risk, weak for returns | Low-medium (after D42) | Defer until D42 HQ stored, then GEO panel |
| ECO regional economics | FRED + ACS + CBP, county/state | Moderate context | Low | Implement as ECO context panel |
| Muni county risk | No fiscal indicators; no muni holdings | Unknown | Medium-high | Defer until muni holdings exist |
| Correlate vs returns | Cross-sectional only; no return history | Not testable with current data | Medium-high | Do not wire; research issue later |
| Local news | County news with topic tags | Low | Low (verify terms) | Optional GEO panel, after term check |

## Blockers and prerequisites

1. D42 HQ resolution: extend the SEC parser to keep street, city, state and ZIP from `addresses.business`,
   store them, and add manual extra locations. Needs a `packages/data` change and approval for any
   new SEC requests.
2. Fix the GIS indicator id contract (point 1 above) and refresh the recorded fixtures (point 2).
3. Price history source for any returns analysis, with terms checked.

## Not done

- No feature code, no GEO or ECO page changes, no GIS data stored.
- Live GIS was read only (GET). No writes to GIS or to `portfolio_v2.json`.
- HQ mapping for holdings was not run. Doing it needs the SEC adapter and a configured SEC User-Agent
  contact, which were not used here.
