# JOBS: Scheduler and Health

## Chrome

- **Context:** `System`. **Function:** `Scheduler and Health`.
- **Subtitle:** `WORKER · {N} JOBS · {worker status}`, for example `WORKER · 9 JOBS · RUNNING`, or `WORKER NOT RUNNING` in `text.message`.
- **Strip:** the portfolio strip.

## Panels

The left column is `flex: 3 1 640px` and the right column is `flex: 2 1 320px`.

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `Scheduled Jobs ▾` | left | `Show history for…` |
| 2 | `Provider Health ▾` | right | — |
| 3 | `Feature Flags ▾` | right, under 2 | — |
| 4 | `Data Quality ▾` | left, under 1 | — |

The mockup has panel 1. [06](../../06-frontend.md#other-pages) adds panels 2–4.

## Tables

**Scheduled Jobs.** Rows 11–29.

| Label | API field | Format | Align | Colour | Click |
|---|---|---|---|---|---|
| Job | `label` | text | left | label | opens the run history popover (last 20 runs: start, duration, status, counts, error) |
| Schedule (ET) | `schedule` | text (e.g. `Daily 17:30`, `15 min (FX open)`) | right | — | — |
| Last Run | `last_run_at` | `Today 17:30` or `MM/DD HH:MM` | right | — | — |
| Result | `last_result` (`OK`, `OK 1 new 10-Q`, `FAILED: <error>`, `DISABLED`, `RUNNING`) | text | right | OK up, FAILED down, DISABLED muted, as words | — |
| Next | `next_run_at` | as Last Run | right | — | — |

**Provider Health.** Rows 31–59.

| Label | API field | Format | Colour |
|---|---|---|---|
| Provider | `provider` | text | label |
| Status | `status` (`ok`, `degraded`, `down`, `disabled: terms`, `disabled: no key`) | text | flag |
| Last OK | `last_ok_at` | date and time | — |
| Terms checked | `terms_checked` | date | — |
| Rate limit | `rate_limit` | text | muted |

**Feature Flags.** Rows 61–69: `NOTIFY_OUTBOUND_ENABLED`, `AI_RUNNER_ENABLED`, `AI_API_ADAPTER_ENABLED` and `BOND_CREDIT_SPREAD_ENABLED`, each `on` or `off`. The flags are read-only here; they change only in the server env ([02](../../02-architecture.md#configuration-and-secrets)).

**Data Quality.** Rows 71–89: one row per flag ([05 § Data-quality flags](../../05-data-sources-and-jobs.md#data-quality-flags)) with Count, Oldest and Example (a link to the affected page, for example `AAPL SURF`).

## Keys

None. Hints: `11-29 job history · 31-59 provider`.

## API

```text
GET /api/jobs            -> {worker: {status, since}, rows: JobRow[]}
GET /api/jobs/{name}/runs?limit=20 -> {rows: RunRow[]}
GET /api/jobs/providers  -> {rows: ProviderRow[]}
GET /api/jobs/flags      -> {rows: {name, on: boolean}[]}
GET /api/jobs/dq         -> {rows: {flag, count, oldest, example_link}[]}
```

Job history comes from [#137](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/137). Providers, flags and data quality are **proposed** for #137 as well.

## States

- **Refresh:** 15 s stale time, and every 30 s while visible.
- **No runs yet** (M3 before M4): the jobs table lists the configured jobs with `Last Run —` and `Result never run`. The table is never empty and never invented ([#134](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/134): "works with empty history").
- **Worker down:** the subtitle is in `text.message`, and Next shows `n/a (worker not running)`.

## Replaces

Nothing in the UI. Today the systemd timers and `hsops` cover this from outside the app.

## Wireframe

```text
[System] ◀ 94) Back  95) Export  96) Settings                                    [ Scheduler and Health ]
WORKER · 9 JOBS · RUNNING
┌Scheduled Jobs ▾──────────────────────────────────────────────────────┐ ┌Provider Health ▾────────────────────┐
│Job                          Schedule (ET)    Last Run    Result  Next│ │31) fred     ok      12/06 17:31     │
│11) Prices and FX close      Daily 17:30      Today 17:30 OK  Mon 17:30│ │32) kalshi   disabled: terms         │
│17) AI digest (Haiku)        Daily 07:00      —           DISABLED  —  │ └─────────────────────────────────────┘
└──────────────────────────────────────────────────────────────────────┘ ┌Feature Flags ▾──────────────────────┐
┌Data Quality ▾────────────────────────────────────────────────────────┐ │61) NOTIFY_OUTBOUND_ENABLED   off    │
│71) stale        3   12/02   AAPL SURF                                │ └─────────────────────────────────────┘
└──────────────────────────────────────────────────────────────────────┘
```
