import { expect, it } from "vitest";

import { registerAll } from "./codes";
import { Registry } from "./registry";
import { resolve } from "./resolve";

it('"PORT 2" goes to tab 2, like typing 2 on PORT', () => {
  const r = new Registry();
  registerAll(r);
  const ctx = { route: { kind: "global", code: "PORT", query: "" } } as never;
  expect(resolve("PORT 2", ctx, r)).toEqual({ kind: "nav", route: { kind: "global", code: "PORT", query: "tab=2" } });
  expect(resolve("PORT 9", ctx, r)?.kind).toBe("error");
});
