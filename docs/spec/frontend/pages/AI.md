# AI: AI Drafts (M6)

Registered in M3 as `planned` (M6). Built in [#156](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/156). The flow is in [07-ai-framework.md § Draft and approval flow](../../07-ai-framework.md#draft-and-approval-flow).

## Chrome

- **Context:** `System`. **Function:** `AI Drafts`.
- **Subtitle:** `DRAFTS ONLY · NOTHING CHANGES WITHOUT YOUR APPROVAL · RUNNER {ON|OFF}`.
- **Strip:** the portfolio strip.
- **Banner** while `AI_RUNNER_ENABLED=0`: `AI runner disabled (AI_RUNNER_ENABLED=0)`.

## Panels

| # | Panel header | Column | ▾ extra items |
|---|---|---|---|
| 1 | `Drafts ▾` | left (`flex: 2 1 480px`) | `Status: draft / applied / rejected / all`, `Kind: narrative / trade / order levels / watchlist` |
| 2 | `Draft {id} · {kind} ▾` | right (`flex: 3 1 640px`) | `Show tool calls` |

## Tables

**Drafts.** Rows 11–59, newest first.

| Label | API field | Format | Colour | Click |
|---|---|---|---|---|
| Created | `created_at` | `MM/DD HH:MM` | label | opens the draft in panel 2 |
| Kind | `kind` | text | — | — |
| Subject | `subject` (ticker, `Portfolio`, `Digest`) | text | — | — |
| Status | `status` (`draft`, `applied`, `rejected`) | text | applied up, rejected muted, as words | — |
| Check | `post_check` (`ok`, `unmatched figures`) | text | unmatched: `text.warning` | — |
| Model | `model` | text | muted | — |

**Draft detail** (panel 2):

- **Narrative:** the text, labelled `Draft` until it is approved. Figures the post-check could not match are underlined in `text.warning`, and their tooltip says `No matching tool result`.
- **Proposal:** a diff table, `Field | Current | Proposed`, for example `Qty | 40 | 50`, `SL | 400.00 | 410.00`, `Watchlist | — | + NVDA`. Current values come from the API. Below it: `Rationale` (text) and `Tool calls` (a list of the tool name, arguments and result timestamp, from `tool_refs`).
- **Actions** (buttons and words):
  - `A` approve: runs the ordinary write path once (`POST /api/ai/drafts/{id}/approve`, idempotent per draft id).
  - `R` reject: keeps the draft with status `rejected`.
  - `E` edit then approve: opens the same form as TRD or WL, prefilled. Submitting it approves the draft with the edits, and records `draft_id` on the resulting rows.
  - Approve and reject both need a `Y` confirmation and the write token.

## Keys

`A`, `R` and `E` act on the open draft, `N` opens the next draft, and `11-59` open a row. Hints: `A approve · R reject · E edit · N next`.

## API

```text
GET  /api/ai/drafts?status=&kind=&limit= -> {rows: DraftRow[], runner_enabled}
GET  /api/ai/drafts/{id}                 -> Draft {id, kind, subject, body?, diff?: {field, current: Val, proposed}[], rationale, tool_refs, post_check, model, created_at, status}
POST /api/ai/drafts/{id}/approve  body {edits?: object} -> {applied_rows: {table, id}[]}
POST /api/ai/drafts/{id}/reject
```

The router is in [#156](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/156) (`app/api/routers/ai.py`). Drafts come from [#154](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/154).

## States

- **Refresh:** 30 s stale time.
- **Empty:** `No drafts`. When the runner is off, the message adds `(runner disabled)`.
- **A draft already applied:** the approve action is `disabled`, with the tooltip `Applied <time>`.

## Replaces

Nothing: this is a new page.

## Wireframe

```text
[System] ◀ 94) Back  95) Export  96) Settings                                             [  AI Drafts ]
DRAFTS ONLY · NOTHING CHANGES WITHOUT YOUR APPROVAL · RUNNER OFF
AI runner disabled (AI_RUNNER_ENABLED=0)
┌Drafts ▾─────────────────────────────────────┐ ┌Draft 42 · order levels ▾────────────────────────────────────┐
│Created     Kind         Subject Status Check │ │Field   Current   Proposed                                   │
│11) 12/06 07:01 order lv MSFT    draft  ok    │ │SL      400.00    410.00                                     │
└──────────────────────────────────────────────┘ │Rationale: …                                                 │
                                                 │A approve · R reject · E edit                                │
                                                 └─────────────────────────────────────────────────────────────┘
```
