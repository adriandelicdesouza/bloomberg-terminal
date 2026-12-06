# HELP: Command Codes

## Chrome

- **Context:** `System`. **Function:** `Command Codes`.
- **Subtitle:** `TYPE A CODE, PRESS ENTER`.
- **Strip:** the portfolio strip.

## Panels

| # | Panel header | ▾ extra items |
|---|---|---|
| 1 | `Command Codes ▾` | `Show planned: on / off` |
| 2 | `Keys ▾` | — |

## Tables

**Command Codes.** Generated from the registry (`all()`); nothing is hand-written. The rows are not numbered, because HELP codes are typed by name, as the mockup shows. The order is the registry order: security codes first, then global codes alphabetically, then actions.

| Label | Source | Align | Click |
|---|---|---|---|
| Code | `code` with its usage (`<TICKER> SURF`, `WL ADD <TICKER>`, `1 to 6`, `BACK / Esc / 94`) | left | dispatches the code. `<TICKER>` is filled with the current or last-viewed security, or `AAPL` if there is none. Number rows (`1 to 6`) and placeholder-only rows are not clickable |
| Opens | `help` + ` (planned, M5)` when planned | left | — |

**Keys.** A static list from [commands.md](../commands.md): `Enter runs`, `Esc clears / goes back`, `/ focuses the command line`, `Up/Down recall`, `95 export`, `96 settings`, `NN opens row NN`, `n.m opens sub-tab`.

## Keys

None.

## API

None: the page is built entirely from the client registry.

## States

None beyond the default. The registry is static.

## Replaces

The `?` help dialog in `cmdbar.js`.

## Wireframe

```text
[System] ◀ 94) Back  95) Export  96) Settings                                      [ Command Codes ]
TYPE A CODE, PRESS ENTER
┌Command Codes ▾──────────────────────────────────────────────────────────────────────────────────────────┐
│Code               Opens                                                                                  │
│<TICKER>           Security, valuation tab (AAPL)                                                         │
│<TICKER> OPT       Options chain, model vs market                                                         │
│...                                                                                                       │
│ALRT               Alerts (planned, M5)                                                                   │
│BACK / Esc / 94    Previous page                                                                          │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```
