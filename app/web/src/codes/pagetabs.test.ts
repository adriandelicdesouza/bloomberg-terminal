// Page tabs on a global page (PORT 2-4) and numbered form fields (TRD 1-7): the resolver's rules.
import { describe, expect, it } from "vitest";

import { Registry, type CodeEntry } from "./registry";
import { resolve } from "./resolve";

const entry = (over: Partial<CodeEntry>): CodeEntry => ({
  code: "PORT",
  scope: "global",
  title: "t",
  strip: "portfolio",
  hints: [],
  status: "live",
  milestone: "M3",
  help: "h",
  ...over,
});

describe("page tabs and fields", () => {
  it("opens a global page's tab by number, bare route for tab 1", () => {
    const reg = new Registry();
    reg.register(entry({ pageTabs: [{ n: 1, label: "Holdings" }, { n: 2, label: "Stats" }] }));
    const global = { kind: "global" as const, code: "PORT", query: "" };
    expect(resolve("2", { route: global }, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "PORT", query: "tab=2" } });
    expect(resolve("1", { route: { ...global, query: "tab=2" } }, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "PORT", query: "" } });
    expect(resolve("3", { route: global }, reg)).toEqual({ kind: "error", message: "No row 3 on this page" });
  });

  it("focuses a numbered field on a page without tabs", () => {
    const reg = new Registry();
    reg.register(entry({ code: "TRD", pageTabs: undefined }));
    const global = { kind: "global" as const, code: "TRD", query: "" };
    expect(resolve("3", { route: global, fields: [1, 2, 3, 4, 5, 6, 7] }, reg)).toEqual({ kind: "field", n: 3 });
    expect(resolve("3", { route: global }, reg)?.kind).toBe("error");
  });
});
