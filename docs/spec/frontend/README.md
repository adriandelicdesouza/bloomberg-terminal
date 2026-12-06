# Frontend specification (detailed)

This folder adds detail to [06-frontend.md](../06-frontend.md). Where the two differ, the approved design ([design/README.md](../design/README.md) and the mockup) wins first, then 06, then this folder. Every place where this folder refines 06 is marked in the text.

| File | What it covers |
|---|---|
| [tokens.md](tokens.md) | Colours by role, type, spacing, z-layers, the IV colour ramp, and the contrast table → `app/web/src/theme/tokens.ts` |
| [components.md](components.md) | Every component: purpose, props, states, keyboard, a11y |
| [commands.md](commands.md) | Command grammar (EBNF), resolution order, registry interface, code table, URLs, history, messages |
| [charts.md](charts.md) | Chart library, theme, interaction rules, the SURF 3D surface, performance budgets |
| [state-and-data.md](state-and-data.md) | Router, store and grid choices, query keys and stale times, writes and the token, the `Val` type, generated types, number and date formatting |
| [testing.md](testing.md) | vitest, the component catalogue, Playwright, visual regression, axe, the contrast test, the bundle budget |
| [pages/](pages/README.md) | One file per page, each with panels, columns, charts, keys, API, states and a wireframe |
| [open-questions.md](open-questions.md) | FQ1–FQ10: choices Adrian decides, each with a recommendation |

The M3 issues on GitHub link to the exact sections they build ([tracking issue #162](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/162)).
