# Claude `-p` and Agent SDK verification (issue #152)

Date: 2026-12-06. Host: Claude Code 2.1.332. Scope: research only, no runner code.
Verdict: workable on paper for the single-user host runner (D28), with one open policy question (section 4). The API adapter remains the fallback.

## 1. Verified facts

| # | Fact | Source / command |
|---|---|---|
| V1 | Installed CLI is `2.1.332 (Claude Code)` | `claude --version` |
| V2 | `-p/--print` exists; `--model` accepts aliases or full names | `claude --help` |
| V3 | `--effort <level>` accepts `low, medium, high, xhigh, max` | `claude --help` |
| V4 | `--mcp-config <configs...>` and `--strict-mcp-config` exist; strict means only servers from `--mcp-config` load | `claude --help` |
| V5 | `--allowedTools` / `--disallowedTools` accept permission-rule syntax such as `Bash(git *)` | `claude --help`; docs "Auto-approve tools" |
| V6 | `--permission-mode` choices: `acceptEdits, auto, bypassPermissions, manual, dontAsk, plan` | `claude --help` |
| V7 | `--permission-prompts none` exists (denies anything that would prompt; needs v2.1.259+) | `claude --help`; docs "Turn off permission prompts" |
| V8 | `--output-format` choices: `text, json, stream-json`; `--json-schema` exists for `-p` | `claude --help`; docs "Get structured output" |
| V9 | `--no-session-persistence` exists (only with `-p`) | `claude --help` |
| V10 | `--max-budget-usd <amount>` exists (only with `-p`) | `claude --help` |
| V11 | No `--max-turns` flag appears in `claude --help` on 2.1.332 (grep for `max-turns` returned nothing). The CLI spend cap is dollar-based. | `claude --help` |
| V12 | `--bare`: Anthropic auth is strictly `ANTHROPIC_API_KEY` or `apiKeyHelper`; OAuth and keychain are never read. Do not use it with the plan login. | `claude --help`; docs "Start faster with bare mode" |
| V13 | "when you're signed in with your Claude plan, the Claude Agent SDK and claude -p still draw from your subscription limits." Article last updated 2026-10-30. The article names Max, Ultra and Team only in the API-credit context. | support.claude.com/en/articles/15036540 (WebFetch, 2026-12-06) |
| V14 | "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK." | code.claude.com/docs/en/agent-sdk/overview (WebFetch, 2026-12-06) |
| V15 | `claude -p` exits 0 on success and non-zero on failure. Invalid flags report to stderr before the run. In-run failures such as missing auth print as the result on stdout. | code.claude.com/docs/en/headless (WebFetch) |
| V16 | With `--output-format json` the payload includes `result`, `session_id`, `total_cost_usd`, `usage`, `permission_denials`. Cost figures are client-side estimates. | code.claude.com/docs/en/headless (WebFetch) |
| V17 | With `-p` and `--mcp-config`, Claude waits up to `MCP_TIMEOUT` (30 s default) for servers. `system/init` reports `mcp_servers` and `mcp_server_errors`. | code.claude.com/docs/en/headless (WebFetch) |
| V18 | Smoke test: `claude -p "reply OK" --model haiku --output-format json --no-session-persistence` exited 0 and returned JSON with `stop_reason: end_turn`, `terminal_reason: completed`, `output_tokens: 4`, `total_cost_usd: 0.00438`, and `modelUsage` keyed `claude-haiku-5-5`. No login prompt appeared. | Run once on this host with the existing login. No login or credential change. |

## 2. Unverified or not checked

- U1. The `result` text of the smoke test was not captured. The output was truncated before that field. A second run was denied by the permission classifier and was not retried. `output_tokens: 4` and `end_turn` make a reply of "OK" likely, but this is inferred.
- U2. `--mcp-config` with `--strict-mcp-config` and `--allowedTools mcp__platform__*` was not tested against a stub MCP server. Issue #152 asks for this. It needs a follow-up run.
- U3. `--permission-mode dontAsk` with MCP allow rules was not run. The docs say `dontAsk` denies calls that would prompt and keeps allow-rule matches. That is documentation, not a test.
- U4. Haiku daily caps on the Pro plan were not measured. `total_cost_usd` is an estimate, not a quota reading.
- U5. Pro-plan coverage for this use is not stated in the fetched article text (see V13).
- U6. `--effort low` and `--json-schema` under the plan login were not exercised.
- U7. Behaviour when the login expires was not tested. The spec's "health error on JOBS" needs a test. Per V15, the runner must check exit code and `is_error`, not only stdout.

## 3. Failure modes to design for

- Invalid flags fail on stderr with non-zero exit. In-run auth failure prints on stdout. The runner must handle both.
- Without `--bare`, `claude -p` loads hooks and `.mcp.json` from the working directory and `~/.claude`. The runner should run from a clean directory and pass `--strict-mcp-config`.
- Background work can extend a run up to the 10-minute idle cap (V15 docs). The runner allows no Bash, so no background work should start.
- `--max-budget-usd` stops background work when reached. It is the only documented CLI spend cap found (V10, V11).

## 4. Open decisions for the owner

1. Terms. V14 bars third-party developers from offering claude.ai login for their products without prior approval. The platform is a single-user personal tool, and V13 says `claude -p` on a plan login draws from subscription limits. Neither source settles whether an automated personal runner is permitted. The owner must decide, or check the terms, before the runner is built.
2. Plan coverage. Confirm Pro coverage (U5) from the account or support.
3. Follow-up tests, each needing approval: U1, U2, U3, U6, U7.
4. If 1 or 2 fails, the spec already makes `AnthropicApiProvider` (D29) the primary path, with API billing approval.

## 5. Spec notes

- `docs/spec/07-ai-framework.md` describes budget as runs per day. The CLI cap is `--max-budget-usd` (V10). Flag names in that spec were confirmed against 2.1.332 except `--max-turns`, which is not used there.
- The spec's `--bare` note is confirmed by V12.
