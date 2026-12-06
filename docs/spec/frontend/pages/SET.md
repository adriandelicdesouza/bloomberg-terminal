# SET / 96: Settings

New in this spec ([FQ7](../open-questions.md#fq7); the default applies until Adrian answers).

## Chrome

- **Context:** `System`. **Function:** `Settings`.
- **Subtitle:** `THIS BROWSER ONLY · NOTHING HERE CHANGES THE SERVER`.
- **Strip:** the portfolio strip.

## Panels

| # | Panel header | ▾ extra items |
|---|---|---|
| 1 | `Write Access ▾` | — |
| 2 | `Display ▾` | — |
| 3 | `About ▾` | — |

**Write Access.** Rows 11–13.
- `11) Token`: a password field with a `12) Save` button and a `13) Clear` button.
- Status line: `Token: set` or `Token: not set`, and `Access: LAN (no token needed)` or `Access: tunnel (token needed for changes)`. The access value comes from `GET /api/auth/whoami`.
- The token is stored in `localStorage` key `term.token`, the same key as today. It is never shown again after saving.
- `Save` checks the token with `POST /api/auth/check` and reports `Token accepted` or `Token rejected`.

**Display.** Rows 21–29: `Time zone America/Toronto (fixed)`, `Number locale en-US (fixed)`. These rows are read-only in M3.

**About.** Rows 31–39: `Web build {git sha}`, `API version {version}`, `Engine version {ENGINE_VERSION}`, and `Spec docs/spec`.

## API

```text
GET  /api/auth/whoami -> {access: "lan"|"tunnel"|"cf_access", token_required_for_writes: boolean}
POST /api/auth/check  (with X-Terminal-Token) -> 204 | 401
GET  /api/health      -> {version, engine_version, ...}
```

`whoami` and `check` are **proposed** for [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112), which owns `app/api/auth.py`.

## Replaces

The `window.prompt` token flow in `frontend/static/auth.js`.

## Wireframe

```text
[System] ◀ 94) Back  95) Export  96) Settings                                           [   Settings ]
THIS BROWSER ONLY · NOTHING HERE CHANGES THE SERVER
┌Write Access ▾──────────────────────────────────┐ ┌About ▾──────────────────────────────┐
│11) Token [••••••••]  [12) Save] [13) Clear]     │ │31) Web build      a1b2c3d           │
│Token: not set · Access: tunnel (token needed)  │ │32) API version    0.3.0             │
└────────────────────────────────────────────────┘ └─────────────────────────────────────┘
```
