# 07 AI framework ([D22](01-decisions.md#d22))

## Rules

- AI writes **narratives and proposals only**. It never produces authoritative numbers.
  - Every number in a narrative must come from a tool result.
  - The draft stores the tool calls it used, so a reader can trace each figure.
- AI **never changes** holdings, trades, orders or the watchlist. Proposal tools write `ai.drafts` rows with status `draft`.
- **Only Adrian applies a draft.** He uses the `AI` page (or the draft panel on a page). Applying runs the ordinary write path (trade entry, watchlist edit, order level change) with its normal validation, and records the draft id on the resulting rows.
- **Off by default.** The runner (`AI_RUNNER_ENABLED=0`) and the API adapter (`AI_API_ADAPTER_ENABLED=0`) ship disabled.
- **Carried-over bans.** ERP's "no AI" ban is superseded for this platform ([01](01-decisions.md#rules-carried-over-from-equity-research-platform-binding)). The bans on fabricated data and sources still apply to AI output.

## Part (a): MCP server

- It is served by the API process under `/mcp`, using the Python MCP SDK (streamable HTTP transport). A stdio entry point (`python -m app.api.mcp`) is also provided for Claude Desktop.
- It uses the same security model as the API: the write token, or LAN or Tailscale trust ([02](02-architecture.md#security-model)).

**Read tools** (no side effects):

| Tool | Returns |
|---|---|
| `portfolio_summary` | NAV, cash by currency, day and total P&L (USD), exposure by class and currency |
| `holdings` | Positions with marks, mark method, P&L, FV gap, TP/SL, warnings |
| `trades` | Trades and orders in a date range |
| `watchlist` | Watchlist entries |
| `valuation` | Latest `val.runs` for a ticker: per-share value, inputs with provenance, engine version, audit |
| `belief` | Belief band and coverage note |
| `signals` | Latest signal families and verdict |
| `options_summary` | IV30, IV rank and percentile, term and skew metrics, rich/cheap |
| `filings` | Recent filings and selected facts with links |
| `rates` | Curve points, key rates, FOMC probabilities |
| `econ_series` | Observations for a series id |
| `pred_markets` | Prediction-market prices for a filter |
| `jobs_status` | Job runs and data-quality flags |
| `fx_research` | Ledger records (read only) |
| `geo_context` | GIS context for an instrument, only once the GIS research issue approves the link |

**Proposal tools** (write drafts only):

| Tool | Writes |
|---|---|
| `draft_narrative(subject, body, tool_refs)` | A narrative draft for a ticker, the portfolio, or the digest |
| `propose_trade(instrument, side, qty, rationale, tool_refs)` | A trade proposal draft. No order is placed |
| `propose_order_levels(position, tp, sl, rationale, tool_refs)` | A TP/SL change draft |
| `propose_watchlist_change(add/remove, instrument, rationale)` | A watchlist change draft |

Tool inputs are validated with the same Pydantic models as the API. Tool results carry source and timestamp fields.

## Part (b): AI runner

The scheduler calls `ai_run(prompt_id, subject)`. On the host, the runner starts headless Claude Code with the platform MCP server attached, roughly:

```text
claude -p "<prompt from app/ai/prompts/<prompt_id>.md with subject>" \
  --model claude-haiku-5-5 \
  --effort low \
  --mcp-config <runtime file pointing at the platform /mcp endpoint> \
  --strict-mcp-config \
  --allowedTools "mcp__platform__*" \
  --permission-mode dontAsk \
  --output-format json \
  --no-session-persistence
```

- **Flags are not final.** Claude Code 2.1.332 on the homeserver lists `-p/--print`, `--model`, `--effort` (low to max), `--mcp-config`, `--strict-mcp-config`, `--allowedTools`, `--permission-mode`, `--output-format` and `--no-session-persistence`. The M6 research issue re-verifies them against the installed version before building.
- **Do not use `--bare`.** It authenticates only with an API key or `apiKeyHelper`, not the Pro login.
- **Only platform MCP tools.** The runner gets no Bash and no file tools.
- **Prompts are versioned files** in `app/ai/prompts/`, for example `nightly_portfolio_review.md`, `ticker_narrative.md` and `digest_summary.md`.
- **Results.** The runner parses the JSON result and stores an `ai.runs` row. It does not parse numbers out of the text.
- **Draft rows.** Drafts are created by the proposal tools during the session, not by the runner.

## Plan login, not the API

- As of 2026-12-06, `claude -p` and the Agent SDK, signed in with a Claude plan, draw from the subscription's usage limits (support.claude.com article 15036540).
- The M6 research issue checks that article and runs a signed-in `claude -p --model claude-haiku-5-5 --effort low` smoke test before any runner code is written.
- The issue also checks that the plan permits this kind of automation. If it does not, the issue says so plainly, and the [API adapter](#provider-interface-and-api-adapter) becomes the primary design.

## Authentication and placement

The proposed placement is on the host ([O18](01-decisions.md#o18)):

- The Claude Code login lives in the user's home on the host.
- The runner runs as a host user process: a small `app.ai.runner` entry point, triggered by the worker over a local socket or HTTP call, or as a systemd user service polling `jobs` for AI tasks.
- It reaches the platform's MCP endpoint over loopback.

Containers never get Claude credentials mounted. Mounting `~/.claude` into a container was considered and rejected: it widens where a long-lived credential lives, and it couples the image to the host login.

If the platform later moves off the homeserver ([D13](01-decisions.md#d13) investigation), the API adapter is the only path that works in a container.

## Draft and approval flow

```text
scheduler -> runner (claude -p) -> MCP read tools -> MCP proposal tools -> ai.drafts (status=draft)
                                                                          |
Adrian on AI page / panel: approve | reject | edit-then-approve ----------+
approve -> ordinary write path (validation, audit) -> rows record draft_id; draft status=applied
```

- **Narratives** are approved for display. An unapproved narrative shows labelled "Draft".
- **Proposals** show a diff of what would change. Approval runs the change once; it is idempotent per draft id.
- **Rejection** keeps the draft for the record.

## Guardrails

- **Allow-list.** Only the platform MCP tools. No shell, no web, no file writes.
- **Budget.** A maximum of runs per day and per job (config). A failed or rate-limited run is recorded, not retried in a loop.
- **Prompts** instruct: cite tool results for every figure; do not estimate missing data; say "unavailable" when a tool returns unavailable.
- **Checking.** A post-check compares numbers in a narrative against the referenced tool results, and flags drafts with unmatched figures.
- **Secrets.** No secrets in prompts. MCP results never include tokens or env values.
- **Off switch.** Nothing runs while `AI_RUNNER_ENABLED=0`.

## Provider interface and API adapter

```text
AIProvider
  run(prompt: str, tools: MCPEndpoint, model: str, effort: str) -> AIRunResult
ClaudeCliProvider   # default; host-side claude -p with the Pro login
AnthropicApiProvider  # disabled
```

To enable `AnthropicApiProvider`:

- Adrian approves API billing.
- An API key goes in the secrets directory (never in tracked files).
- Set `AI_API_ADAPTER_ENABLED=1`.
- The adapter uses the Anthropic Python SDK's tool runner (or the Agent SDK) with the same MCP tools, model `claude-haiku-5-5` and the same budget rules.
- Add `anthropic` to the dependency set ([O15](01-decisions.md#o15)).

It can run inside the `worker` container.

## Limits (stated plainly)

- **Plan usage caps apply.** A run can fail when the plan's limit is reached. Jobs record this and try the next scheduled slot.
- **Single user.** The runner acts only for Adrian's account.
- **The host must be signed in** to Claude Code. If the login expires, AI jobs fail with a health error on `JOBS` until Adrian signs in again.
- **Haiku at low effort is for summaries and proposals,** not for analysis that needs authority. Authoritative numbers always come from the engines.
