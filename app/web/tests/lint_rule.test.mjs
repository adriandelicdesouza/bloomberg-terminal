import { ESLint } from "eslint";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const root = fileURLToPath(new URL("..", import.meta.url));

describe("no-arithmetic-on-Val lint rule", () => {
  const eslint = new ESLint({ cwd: root });
  it("rejects a.value * 2 and parseFloat in a pages fixture", async () => {
    const [result] = await eslint.lintFiles(["lint-fixtures/pages/arithmetic.tsx"]);
    const msgs = result.messages.filter((m) => m.ruleId === "no-restricted-syntax");
    expect(msgs.map((m) => m.line)).toEqual([5, 6]);
  });
  it("allows formatting without arithmetic", async () => {
    const [result] = await eslint.lintFiles(["lint-fixtures/pages/allowed.tsx"]);
    expect(result.messages.filter((m) => m.ruleId === "no-restricted-syntax")).toEqual([]);
  });
}, 30000);
