import { describe, expect, it } from "vitest";

import { compsLines, multipleText, type CompsBody, type CompsLine } from "./CompsPanel";

const body: CompsBody = {
  subject: {
    ticker: "PEER1",
    source: "SEC 10-K annual facts, fiscal year end 2024-12-31",
    as_of: "2025-03-03",
    status: "ok",
    multiples: {
      "EV/EBITDA": { status: "ok", value: "20.80" },
      "P/E": { status: "unavailable", reason: "price: no price on file" },
      "EV/Sales": { status: "ok", value: "5.20" },
    },
  },
  peers: {},
  stats: {},
  peer_count: 0,
};

describe("comps panel formatting", () => {
  it("prints a value with its multiple sign and keeps the reason when missing", () => {
    expect(multipleText({ status: "ok", value: "20.80" })).toBe("20.80x");
    expect(multipleText({ status: "unavailable", reason: "no price on file" })).toBe(
      "Unavailable (no price on file)",
    );
  });

  it("never shows a missing multiple as zero", () => {
    expect(multipleText(undefined)).toBe("Unavailable");
  });

  it("builds the subject row with its source and date", () => {
    const rows = compsLines(body);
    expect(rows).toHaveLength(1);
    const row = rows[0] as CompsLine;
    expect(row.ticker).toBe("PEER1");
    expect(row["EV/EBITDA"]).toBe("20.80x");
    expect(row["P/E"]).toBe("Unavailable (price: no price on file)");
    expect(row.asOf).toBe("2025-03-03");
    expect(row.source).toContain("10-K");
  });
});
