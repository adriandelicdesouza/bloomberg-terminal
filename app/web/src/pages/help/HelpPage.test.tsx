// Static render of HELP (SAMPLE DATA is not used: the page is built from the registry only).
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { CODES } from "../../codes/codes";
import type { CodeEntry } from "../../codes/registry";
import { HelpView, openedBy, usageOf } from "./HelpPage";

const wlEntry = CODES.find((e) => e.code === "WL") as CodeEntry;
// AI went live in #156, so no registry entry is planned. A synthetic one keeps the planned label covered.
const plannedEntry: CodeEntry = { ...wlEntry, code: "PLANX", help: "AI drafts", status: "planned", milestone: "M6" };
const valEntry = CODES.find((e) => e.code === "VAL") as CodeEntry;

describe("HELP", () => {
  it("lists every registry entry and labels planned codes", () => {
    const html = renderToStaticMarkup(<HelpView entries={[...CODES, plannedEntry]} />);
    expect(html).toContain("Command Codes ▾");
    expect(html).toContain("Keys");
    expect(html).toContain("AI drafts (planned, M6)");
    expect(html).toContain("Portfolio overview; PORT 2 Stats, 3 History, 4 Checks");
    expect(html).toContain("Enter runs");
  });

  it("shows a code registered in the test registry without editing the page", () => {
    const extra: CodeEntry = { ...plannedEntry, code: "TESTX", help: "Test-only code", status: "live", milestone: "M3" };
    const html = renderToStaticMarkup(<HelpView entries={[...CODES, extra]} />);
    expect(html).toContain("TESTX");
    expect(html).toContain("Test-only code");
  });

  it("puts a placeholder usage in text and no click target for argument rows", () => {
    expect(usageOf(valEntry)).toEqual({ text: "<TICKER>", command: "AAPL" });
    expect(usageOf(wlEntry).command).toBeNull();
    expect(usageOf(wlEntry).text).toBe("WL ADD <TICKER> or DEL <TICKER>");
    expect(openedBy(plannedEntry)).toBe("AI drafts (planned, M6)");
  });
});
