# WIRP: Rate Probabilities

## Chrome

- **Context:** `Fed Funds`. **Function:** `Rate Probabilities`.
- **Subtitle:** `FOMC MEETING-BY-MEETING IMPLIED PATH`.
- **Strip:** the portfolio strip.

## Panels

The left column is `flex: 3 1 600px` and the right column is `flex: 2 1 320px`.

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `Implied Policy Path · Fed Funds Target · Current {range} ▾` | left | `Show venues: both / Kalshi / Polymarket`, `Gap threshold (pts)` (read-only, from config) |
| 2 | `Implied Rate Path ▾` | right | — |

## Tables

**Meetings.** Rows 11–29, one per FOMC meeting, in date order.

| Label | API field | Format | Align | Colour | Click |
|---|---|---|---|---|---|
| Meeting | `meeting_date` | `MM/DD/YY` | left | label | `PRED` filtered by that meeting |
| Implied Rate | `implied_rate` | `ratePct`, no `%` | right | — | — |
| Chg bp | `chg_bp` (against the current target midpoint) | `bp` | right | sign | — |
| P(Cut) | `p_cut` | `prob` | right | — | — |
| P(Hold) | `p_hold` | `prob` | right | — | — |
| P(Hike) | `p_hike` | `prob` | right | — | — |
| Kalshi | `venues.kalshi.p_cut` | `prob` | right | — | — |
| Polymarket | `venues.polymarket.p_cut` | `prob` | right | — | — |
| Atl Fed | `venues.atlfed.p_cut` | `prob` | right | — | — |
| Gap | `gap_pts` | `pts` | right | flag `venue_gap` (over 5 pts): `text.warning` and a `GAP` word | — |

- **Implied rate and P(·):** the API computes the blend. The UI shows where each value comes from in the tooltip.
- **Atl Fed column:** the Atlanta Fed Market Probability Tracker cross-check, from [06](../../06-frontend.md#wirp-rate-probabilities). The mockup does not have it; it goes after Polymarket. It depends on the FOMC window mapping ([#204](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/204)). Until that is decided, the column shows `n/a` with the reason `pending #204`.
- **Venue availability:** Kalshi depends on [#203](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/203) and Polymarket on [#88](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/88). An unapproved or unavailable venue shows `n/a` with its reason, and Gap shows `n/a` when fewer than two venues have values.
- **Footnote** (from the mockup): `Probabilities from Kalshi and Polymarket FOMC markets (free public APIs), cross-checked with the Atlanta Fed tracker. Gap flags venue disagreement over 5 pts.` The sentence is trimmed to the venues that are actually live.

## Chart

**Implied Rate Path.** A LineChart with dots. The x axis is the meeting (`MM/DD` labels), the first point is the current target midpoint, and the y axis is the rate in %. Implied series in `chart.s1` (2px) with dots of radius 3. Hover shows `meeting implied P(cut) P(hold) P(hike)`.

## Keys

`K` (Kalshi only), `Y` (Polymarket only) and `B` (both) filter the venues. Hints: `K/Y/B venues · RATES curve · PRED markets`.

## API

```text
GET /api/pred/fomc -> {current_target: {low, high}, rows: MeetingRow[], path: {meeting, implied: Val}[], venues_status: {kalshi, polymarket, atlfed: Val<"ok">}, as_of}
MeetingRow { meeting_date; implied_rate: Val; chg_bp: Val; p_cut: Val; p_hold: Val; p_hike: Val;
             venues: {kalshi?: {p_cut: Val; p_hold: Val; p_hike: Val; market_id}, polymarket?: {...}, atlfed?: {...}}; gap_pts: Val; flags: Flag[] }
```

These are proposed for [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112) (pred routes), with data from [#87](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/87), [#88](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/88) and [#89](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/89).

## States

- **Refresh:** 60 s stale time, and every 5 min while visible.
- **No venue available:** the whole panel shows `Unavailable · No FOMC market source available (Kalshi: <reason>; Polymarket: <reason>)`.
- **CME FedWatch:** never shown. It is not free ([05](../../05-data-sources-and-jobs.md)).

## Replaces

Nothing: this is a new page.

## Wireframe

```text
[Fed Funds] ◀ 94) Back  95) Export  96) Settings                                  [ Rate Probabilities ]
FOMC MEETING-BY-MEETING IMPLIED PATH
┌Implied Policy Path · Fed Funds Target · Current 3.50-3.75 ▾─────────────────────┐ ┌Implied Rate Path ▾─────┐
│Meeting   Implied Chg bp P(Cut) P(Hold) P(Hike) Kalshi Polymarket AtlFed  Gap    │ │3.6 ●                   │
│11) 01/27/27  3.58   -4   18%    80%     2%     17%     24%       n/a   7 GAP   │ │3.4    ●  ●             │
│...                                                                              │ │3.2          ●  ●  ●    │
│Probabilities from Kalshi and Polymarket ... Gap flags disagreement over 5 pts.  │ │ 01/27 03/17 ...        │
└─────────────────────────────────────────────────────────────────────────────────┘ └────────────────────────┘
```
