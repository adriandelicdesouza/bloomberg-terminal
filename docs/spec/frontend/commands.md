# Command grammar, registry and history

Extends [06-frontend.md § Navigation behaviour](../06-frontend.md#navigation-behaviour-d17) and [§ Code registry](../06-frontend.md#code-registry). The behaviour matches the approved mockup's `run()`, `nav()` and `back()` ([design/terminal-mockup.dc.html](../design/terminal-mockup.dc.html)), generalised to a registry.

Code: `app/web/src/codes/` (`grammar.ts`, `parse.ts`, `resolve.ts`, `registry.ts`) and `app/web/src/shell/history.ts`. The parser and resolver are pure functions of `(line, context, registry)`, so they are unit-tested without a DOM.

## Grammar

The line is trimmed, upper-cased and split on runs of whitespace before parsing. Tokens are matched by the grammar; meaning is then assigned by [resolution](#resolution-order).

```ebnf
line          = ws , [ command ] , ws ;
command       = action
              | number_ref
              | page_key
              | code_cmd
              | security_cmd ;

action        = "BACK" | "<" | "94" | "95" | "96" ;     (* 94 back, 95 export, 96 settings *)

number_ref    = tab_ref | row_ref ;
tab_ref       = digit1_9 , [ "." , digit1_9 ] ;          (* "3", "3.2" *)
row_ref       = digit1_9 , digit ;                       (* "11" .. "93"; 94-99 reserved *)

page_key      = letter | "0" ;                           (* single key registered by the current page *)

code_cmd      = code , { sp , arg } ;                    (* "PORT", "WL ADD AAPL", "ECO CPIAUCSL" *)
code          = upper , upper , { upper | digit } ;      (* 2-8 chars, registered global codes *)
arg           = ? any non-space token ? ;

security_cmd  = ticker , [ sp , exchange ] , [ sp , sec_func ] , [ sp , tab_ref ] ;
ticker        = tchar , { tchar } ;                      (* 1-12 chars, regex ^[A-Z0-9.^=-]{1,12}$ *)
tchar         = upper | digit | "." | "^" | "=" | "-" ;
exchange      = upper , upper ;                          (* US, CN, LN, GR, ... from the exchange map *)
sec_func      = "VAL" | "OPT" | "SURF" | "DES" | "FA" | "OWN" | "GP" | ? other registered security codes ? ;

sp            = " " , { " " } ;
ws            = { " " } ;
digit         = "0" | digit1_9 ;
digit1_9      = "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" ;
upper         = "A" | ... | "Z" ;
letter        = upper ;
```

Examples: `AAPL`, `AAPL SURF`, `AAPL SURF 3.2`, `SHOP CN VAL`, `SHOP.TO`, `^GSPC`, `SPX` (alias map from PR #37), `EURUSD=X GP`, `3`, `3.2`, `14`, `M`, `PORT`, `WL ADD MSFT`, `ECO CPIAUCSL`, `BACK`, `94`.

## Resolution order

For one parsed line, the first rule that matches wins:

0. **Actions.** `BACK`, `<`, `94` go back; `95` exports; `96` opens settings. These win everywhere, which is why rows and fields never use numbers 94–99.
1. **Page-local keys.** A one-character line that the current page (or its active tab/sub-tab) registered, e.g. `C`, `P`, `M`, `E`, `0`, `T` on SURF. Pages list every key in KeyHints.
2. **Numbers.**
   - `n` (1–9) when the current function has tabs: open tab `n`. On a page without tabs: focus form field `n` or open row `n` if registered.
   - `n.m`: sub-tab `m` of tab `n` (from any tab of the same security; `3.2` from VAL opens SURF sub-tab 2).
   - `NN` (10–93): the numbered row `NN` on the current view ([numbered rows](#numbered-rows)).
   - No match: error `No tab 7 on this page` / `No row 58 on this page`.
3. **Global codes.** The first token is a registered global code (or alias). Remaining tokens go to the page as `args`. A planned code gives the planned message. A security-scoped code typed alone (`SURF`) opens it for the current security if there is one, otherwise errors.
4. **Securities.** The first token matches `ticker`. If the second token is an exchange code it qualifies the ticker; the next token, if a registered security function, picks the tab; a trailing `tab_ref` picks the sub-tab. A bare ticker opens tab 1 (VAL). Resolution goes through `GET /api/instruments/resolve?q=<ticker>[&exch=<exchange>]`.
   - A ticker that collides with a global code (e.g. `FX`, `WL`) or a page key (e.g. `C` on SURF) is reached with its exchange or a function: `FX US`, `C US VAL`.
5. **Error.** `Unknown code X (type HELP)`.

Resolution for steps 0–3 is synchronous. Step 4 shows `Looking up X…` in the message area until the resolve call returns (cached per ticker for the session).

## Registry interface

```ts
// app/web/src/codes/registry.ts
export type Scope = "global" | "security";

export interface CodeEntry {
  code: string;                  // "SURF", "PORT"
  scope: Scope;
  aliases?: string[];            // ["GIS"] for GEO
  title: string;                 // red function block text: "Vol Surface"
  context?: (ctx: RouteCtx) => string;   // amber context block: "AAPL US Equity", "Portfolio USD"
  subtitle?: (ctx: RouteCtx) => string;
  strip: "quote" | "portfolio";
  tab?: number;                  // security tab number (1-6)
  tabLabel?: string;             // "Vol Surface"
  subtabs?: { n: number; label: string; key: string }[];   // 3.1 .. 3.8
  hints: Hint[];                 // status-bar hints
  pageKeys?: PageKey[];          // page-local single keys
  args?: ArgSpec;                // e.g. WL: ADD|DEL <TICKER>; ECO: <SERIES_ID>
  status: "live" | "planned";
  milestone: "M3" | "M4" | "M5" | "M6";
  help: string;                  // HELP description
  exportable?: boolean;          // enables 95) Export
  page: React.LazyExoticComponent<React.ComponentType<PageProps>>;
}

export interface PageKey { key: string; label: string; run: (ctx: RouteCtx) => Command; }
export interface Hint { key: string; text: string; command: string; }

export function register(entry: CodeEntry): void;          // throws on duplicate code/alias/key
export function lookup(code: string): CodeEntry | undefined;
export function all(): CodeEntry[];                         // HELP source, sorted by scope then code
```

- Each page module calls `register()` from its own `register.ts`, imported once by `app/web/src/codes/index.ts`. Tests assert that no two entries share a code or alias, and that every `pageKeys` key is a single character not equal to a digit 1–9.
- `Command` is the resolved, serialisable form: `{kind: "nav", route} | {kind: "back"} | {kind: "export"} | {kind: "settings"} | {kind: "local", key} | {kind: "error", message}`. Mouse handlers build the same command string and call the same `run(line)`; a test checks every clickable element's `data-cmd` against `run()`.

### Numbered rows

- Pages register visible numbered rows with `useRowNumbers(map: Record<number, Command>)`. The map is replaced when the tab, sort or data changes, so `NN` always means the row the user sees with that number.
- Numbering ranges per panel are fixed in each page file (e.g. PORT holdings 11–39, allocation 41–49) so numbers stay stable while data loads.
- Ranges never include 94–99.

### Focus

- The command line has focus on load and after each navigation.
- Pressing a printable key while focus is on the page body (not on an input, select or textarea) moves focus to the command line and types the key there. `/` also focuses the line (kept from today's `cmdbar.js`) without typing it.
- Tab and Shift+Tab move through links, tabs, rows and buttons in DOM order.

## Code table

`status` and `milestone` are the registry fields. HELP shows every row; `planned` rows are labelled `(planned)` and typing them gives the planned message.

| Code | Scope | Tab | Title (function block) | Context block | Milestone |
|---|---|---|---|---|---|
| `<TICKER>`, `VAL`, `1` | security | 1 | Valuation | `{TICKER} {EXCH} Equity` | M3 |
| `OPT`, `2` | security | 2 | Options | same | M3 |
| `SURF`, `3`, `3.1`–`3.8` | security | 3 | Vol Surface | same | M3 |
| `DES`, `4` | security | 4 | Description | same | M3 |
| `FA`, `5` | security | 5 | Financials | same | M3 |
| `OWN`, `6` | security | 6 | Ownership | same | M3 |
| `GP` | security | — | Price Graph | same | M3 |
| `PORT` | global | — | Portfolio Overview | Portfolio USD | M3 |
| `TRD` | global | — | Trades and Orders | Portfolio USD | M3 |
| `WL` (`WL ADD <T>`, `WL DEL <T>`) | global | — | Watchlist | Portfolio USD | M3 |
| `FX` | global | — | FX Research | EURUSD Curncy | M3 |
| `RATES` | global | — | Rates and Curves | US Rates | M3 |
| `WIRP` | global | — | Rate Probabilities | Fed Funds | M3 |
| `PRED` | global | — | Prediction Markets | Markets | M3 |
| `ECO` (`ECO <SERIES>`) | global | — | Economic Data | Economics | M3 |
| `VOLS` | global | — | Vol Screener | Markets | M3 |
| `CAL` (`CAL [PORT\|WL\|MACRO] [7D\|30D\|90D]`) | global | — | Catalyst Calendar | Calendar | M3 |
| `GEO` (alias `GIS`, [D27](../01-decisions.md#d27)) | global | — | GIS Map | Geo | M3 |
| `JOBS` | global | — | Scheduler and Health | System | M3 (data M4) |
| `HELP` | global | — | Command Codes | System | M3 |
| `SET` (also `96`) | global | — | Settings | System | M3 |
| `ALRT` | global | — | Alerts | System | M5 |
| `NEWS` (`NEWS <query>`, `<TICKER> NEWS`) | global and security | — | News | Markets | M5 |
| `AI` | global | — | AI Drafts | System | M6 |
| `BACK`, `<`, `94`, Esc | action | — | — | — | M3 |
| `95` | action | — | Export current page's exportable tables as CSV | — | M3 |
| `MKT`, `PORT` tabs `2`–`4`, `<TICKER> DCF` | proposed | — | see [FQ9](open-questions.md#fq9) | — | not scheduled |

`SET` and `95) Export` are new in this spec; see [FQ7](open-questions.md#fq7) for their default behaviour.

## URLs

| Page | URL |
|---|---|
| Global page | `/{CODE}` e.g. `/PORT`, `/WIRP` |
| Global page with arg | `/{CODE}/{ARG}` e.g. `/ECO/CPIAUCSL` |
| Security tab | `/{SEC}/{FUNC}` e.g. `/AAPL/VAL` |
| Security sub-tab | `/{SEC}/{FUNC}/{n.m}` e.g. `/AAPL/SURF/3.2` |
| Security, non-US or colliding | `{SEC}` is `TICKER EXCH` URL-encoded: `/SHOP%20CN/VAL`, `/FX%20US/VAL` |
| Root | `/` redirects (replace) to `/PORT` |

- The first path segment is matched against global codes first; anything else is a security.
- Page-local view state that changes what is shown goes in the query string: `?axis=delta|mny`, `exp=listed|tenors`, `side=bid|mid|ask`, `asof=YYYY-MM-DD|live`, `lv=1`, `strikes=1`, `match=1`, `sort=col:asc`, `range=1Y`, `expiry=2026-12-18`. Defaults are omitted from the URL.
- The API never sees these URLs; they are client routes served by the SPA fallback ([#135](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/135)).

## History

- The app keeps a stack `HistoryEntry = {route: string, query: string, label: string}` (label as shown in the breadcrumb: `AAPL SURF 3.2`). Max 50 entries, as the mockup.
- **Navigation** (any command that changes route): `history.pushState({idx}, "", url)` and push onto the stack. Navigating to the current route is a no-op (no duplicate entry).
- **View toggles** (query only): `history.replaceState`. They do not create entries, so `BACK` leaves the page rather than undoing a toggle; reload and forward restore them.
- **Back** (`BACK`, `<`, `94`, Esc on empty line, `◀ 94) Back` button): if `idx > 0`, `history.back()`; the `popstate` handler moves the stack pointer. If `idx === 0`: message `Nothing to go back to`.
- **Browser back/forward:** `popstate` reads `state.idx` and renders that entry; the stack pointer follows. Forward entries are kept until a new navigation truncates them (browser semantics).
- **Reload and deep link:** the URL is parsed into a command and run without pushing; the stack starts with that entry at `idx 0` (`replaceState({idx: 0})`). Entries from before the reload are not restored; the browser's own back still works and is handled by `popstate` like any other.
- **Breadcrumb:** the last five entries before the current one, plus the current one.
- **Unknown URL:** renders HELP with message `Unknown page /X (type HELP)` and `replaceState` to `/HELP`.

## Messages

Shown in the MessageArea, word for word (`X` is the token as typed, upper-cased):

| When | Message | Kind |
|---|---|---|
| No rule matched | `Unknown code X (type HELP)` | error |
| Planned code | `X is planned for a later milestone (M5)` | info |
| Back with empty stack | `Nothing to go back to` | info |
| Tab number not on page | `No tab N on this page` | error |
| Sub-tab not on page | `No tab N.M on this page` | error |
| Row number not on page | `No row NN on this page` | error |
| Security code without a security | `X needs a security (type <TICKER> X)` | error |
| Resolve in flight | `Looking up X…` | info |
| Resolve: not found | `No security found for X` | error |
| Resolve: ambiguous | `X matches several securities: A US, A CN (type one with its exchange)` | error |
| Resolve: API unavailable | `Cannot look up X right now: <reason>` | error |
| Bad argument | `X expects <ARGSPEC> (type HELP)` e.g. `WL expects ADD <TICKER> or DEL <TICKER> (type HELP)` | error |
| Export, nothing exportable | `Nothing to export on this page` | info |
| Export done | `Exported N rows to <file>.csv` | info |
| Write blocked | `Read only: set the write token with 96 (Settings)` | error |
| Write rejected by server | `<Action> rejected: <server message>` | error |
| Write done | `<Action> done: <server summary>` e.g. `Trade 1042 booked` | info |
| Unknown URL | `Unknown page /X (type HELP)` | error |
