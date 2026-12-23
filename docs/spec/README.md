# Unified investment platform: specification

This is the plan for consolidating Adrian's finance repositories into one private platform inside this repository. Approved decisions are dated 2026-12-06.

| File | What it covers |
|---|---|
| [00-overview.md](00-overview.md) | Purpose, scope, non-goals, glossary |
| [01-decisions.md](01-decisions.md) | Approved decisions D1–D51 (dated sections up to 2026-12-07), proposed/open items (O-items), corrections from the code. Numbers referenced in the corrections table (D59–D63) belong to unmerged branch work and are not approved decisions (DG-09 in [../DOC_GAPS.md](../DOC_GAPS.md)) |
| [02-architecture.md](02-architecture.md) | Monorepo layout, dependency direction, processes, config, security |
| [03-data-model.md](03-data-model.md) | Postgres entities, the forex Parquet store |
| [04-engines-and-analytics.md](04-engines-and-analytics.md) | erp_engine as the single valuation path, geometry, oracle, options, surface, bonds, portfolio analytics |
| [05-data-sources-and-jobs.md](05-data-sources-and-jobs.md) | Provider interfaces, source limits, schedule, data-quality flags |
| [06-frontend.md](06-frontend.md) | Terminal UI, command codes, page inventory, contracts |
| [frontend/](frontend/README.md) | Detailed frontend spec: tokens, components, command grammar, charts, state and data, tests, per-page specs, open frontend questions (FQ1–FQ10) |
| [07-ai-framework.md](07-ai-framework.md) | MCP server, `claude -p` runner, drafts and approval |
| [08-testing-and-ci.md](08-testing-and-ci.md) | CI gates, fixtures, golden-file policy |
| [09-migration-plan.md](09-migration-plan.md) | History-preserving imports, reconciliation, data migration, cutover, archiving |
| [10-milestones.md](10-milestones.md) | M0–M6, exit criteria, tracking issues |
| [12-valuation-input-graphs.md](12-valuation-input-graphs.md) | Proposed: graphs for every valuation input, CAGR windows, hover histograms, drag-to-reshape forecast, scenarios. Open questions for Adrian |
| [13-three-statement-model.md](13-three-statement-model.md) | Proposed: one running three-statement model that valuation inputs feed. Design and open questions for Adrian |
| [14-native-binaries-1.0.md](14-native-binaries-1.0.md) | Proposed: release 1.0 native binaries for x64 and arm64, the D13 change, and the decisions needed (D-N1 to D-N5) |
| [11-issue-templates.md](11-issue-templates.md) | The four issue shapes (work task, decision, tracker, spec change), their headings and labels |

Approved seed files (sources of truth for their topics):

- [data-sources.md](data-sources.md): which data sources may be used.
- [design/README.md](design/README.md) and [design/terminal-mockup.dc.html](design/terminal-mockup.dc.html): look, codes and screens.
- [CLAUDE_CODE_PROMPT.md](CLAUDE_CODE_PROMPT.md): the planning prompt this spec was written from.

Agents start with the root [CLAUDE.md](../../CLAUDE.md).
