# app/web

The React terminal (D15). Spec: [docs/spec/frontend/](../../docs/spec/frontend/README.md).

```bash
npm ci
npm run dev         # http://localhost:5173, proxies /api to :8080
npm run typecheck   # tsc --noEmit (strict)
npm run lint        # eslint, incl. the no-arithmetic-on-Val rule for src/pages and src/design
npm test            # vitest run
npm run build && node ../../scripts/check_bundle.mjs   # bundle budgets
```

Layout: `src/{api,codes,shell,design,charts,format,theme,pages,fixtures}`.
`lint-fixtures/` holds files that the lint-rule test expects to fail; they are not built.

Rules: the browser does no financial maths, shows every value as a `Val` with its state, never
uses TradingView, and keeps text contrast ≥ 4.5:1.
