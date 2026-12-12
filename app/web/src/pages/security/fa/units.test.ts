import { describe, expect, it } from "vitest";

import type { Val } from "../../../api/val";
import { amountFormat, ownershipRows, ratioRows, statementUnit, unitLabel } from "./FaPage";
import type { FaLine } from "../types";

const okVal = (value: string): Val<string> => ({ status: "ok", value, source: "t", as_of: "2026-01-01" });
const line = (key: string, label: string) => ({ key, label, statement: "income", cells: {} }) as unknown as FaLine;

describe("FA units", () => {
  it("labels share counts and per-share lines, leaves dollar lines alone", () => {
    expect(unitLabel(line("revenue", "Revenue"))).toBe("Revenue");
    expect(unitLabel(line("eps", "Diluted EPS"))).toContain("USD per share");
    expect(unitLabel(line("shares", "Diluted shares"))).toContain("shares");
    expect(amountFormat(line("shares", "Diluted shares"))("15000000000.000000")).toBe("15,000,000,000");
  });

  it("statement header says USD m, not USD (USD)", () => {
    expect(statementUnit({ unit: "USD", currency: "USD" })).toBe("USD m");
    expect(statementUnit(undefined)).toBe("USD m");
  });

  it("ratio x format and ownership counts have no long decimals", () => {
    const [r] = ratioRows([{ key: "current_ratio", label: "Current ratio", format: "x", value: okVal("1.123456") }] as never);
    expect(r?.value).toMatchObject({ value: "1.12x" });
    const rows = ownershipRows([
      { key: "shares_outstanding", label: "Shares outstanding", value: okVal("15000000000.000000") },
      { key: "institutional_pct", label: "Inst %", value: okVal("61.2345") },
    ]);
    expect(rows[0]?.value).toMatchObject({ value: "15,000,000,000" });
    expect(rows[1]?.value).toMatchObject({ value: "61.2%" });
  });
});
