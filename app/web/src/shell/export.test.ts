// #602: an export cell is the API value, or n/a when the API did not supply one. Never a made-up number.
import { describe, expect, it } from "vitest";

import { toCsv, valCsv } from "./export";

describe("export cells", () => {
  it("writes the value for ok and stale, n/a for unavailable", () => {
    expect(valCsv({ status: "ok", value: "24.5", source: "t", as_of: "2026-12-12" })).toBe("24.5");
    expect(valCsv({ status: "stale", value: "1.2", source: "t", as_of: "2026-12-12", reason: "old" })).toBe("1.2");
    expect(valCsv({ status: "unavailable", reason: "none" })).toBe("n/a");
    expect(valCsv({ status: "warming_up", reason: "warming" })).toBe("n/a");
  });
  it("quotes a field that holds a comma", () => {
    expect(toCsv({ header: ["a", "b"], rows: [["x,y", "1"]] })).toBe('a,b\r\n"x,y",1\r\n');
  });
});
