# ALRT: Alerts (M5)

Registered in M3 as `planned` (M5). Built in [#151](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/151) after [#147](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/147)–[#150](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/150).

## Chrome

- **Context:** `System`. **Function:** `Alerts`.
- **Subtitle:** `RULES · EVENTS · OUTBOUND {PAUSED|ON}`.
- **Strip:** the portfolio strip.
- **Banner** while `NOTIFY_OUTBOUND_ENABLED=0`: `Notifications paused (development)` ([D21](../../01-decisions.md#d21)).

## Commands

- `ALRT`: open the page.
- `<TICKER> ALRT`: open the page with the New Rule form prefilled with the ticker (today's `cmdbar.js` behaviour).

## Panels

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `Events ▾` | left (`flex: 3 1 640px`) | `Show: unacknowledged / all`, `Acknowledge all` |
| 2 | `Rules ▾` | right (`flex: 2 1 380px`) | — |
| 3 | `New Rule ▾` | right, under 2 | — |

## Tables

**Events.** Rows 11–59, newest first.

| Label | API field | Format | Colour | Click |
|---|---|---|---|---|
| Time | `fired_at` | `MM/DD HH:MM` | label | — |
| Kind | `kind` (`threshold`, `tp_hit`, `sl_hit`, `holding`, `digest`) | text | — | — |
| Security | `display_name` | text | — | `<TICKER>` |
| Message | `message` | text | sl_hit down, tp_hit up, as words | — |
| Delivered | `delivered` (`dashboard`, or `paused` while outbound is off) | text | muted | — |
| Ack | `acked_at` | `—`, or the time | — | `ACK NN` acknowledges the row (`POST /api/alerts/events/{id}/ack`) |

**Rules.** Rows 61–89: Security | Condition (`price above`, `price below`, `% change above`, …) | Threshold | Status (`active`, `paused`) | Created. `DEL NN` deletes a rule after a `Y` confirmation.

**New Rule.** Fields: `1) Security`, `2) Condition`, `3) Threshold`, `4) Add`.

## Keys

`ACK NN`, `DEL NN`, and `1`–`4` for the form. Hints: `ACK NN acknowledge · DEL NN delete rule · 1-4 new rule`.

## API

```text
GET  /api/alerts/events?ack=false -> {rows: EventRow[], outbound_enabled}
POST /api/alerts/events/{id}/ack
GET  /api/alerts/rules            -> {rows: RuleRow[]}
POST /api/alerts/rules  body {instrument, condition, threshold}
DELETE /api/alerts/rules/{id}
```

The routes come from [#147](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/147). The shapes are proposed. Writes need the token.

## States

- **Refresh:** 30 s stale time, and every 60 s while visible.
- **Empty:** `No alert events` and `No rules · fill New Rule below`.

## Replaces

The vanilla Alerts page (`/api/alerts`, `/api/alerts/check`; Active Alerts, Alert Log and Price Alerts).

## Wireframe

```text
[System] ◀ 94) Back  95) Export  96) Settings                                            [    Alerts ]
RULES · EVENTS · OUTBOUND PAUSED
Notifications paused (development)
┌Events ▾───────────────────────────────────────────────────────────┐ ┌Rules ▾───────────────────────────────┐
│Time        Kind     Security Message                Delivered  Ack │ │61) AAPL price above 260.00  active  │
│11) 12/06 15:58 sl_hit SHOP   SL 98.00 crossed       paused      —  │ └─────────────────────────────────────┘
└────────────────────────────────────────────────────────────────────┘ ┌New Rule ▾───────────────────────────┐
                                                                       │1) Security 2) Condition 3) Thr [4) Add]│
                                                                       └─────────────────────────────────────┘
```
