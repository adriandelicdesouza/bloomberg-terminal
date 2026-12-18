import { describe, expect, it } from "vitest";
import { negativeCashCurrencies, negativeCashWarning, type TradePreview } from "./TrdPage";

const preview = (cash_after: Record<string, string>): TradePreview =>
  ({ status: "ok", account: "MAIN", cash_after, cash_before: {}, cash_delta: {} }) as unknown as TradePreview;

describe("negative post-trade cash warning", () => {
  it("flags only currencies whose cash after the trade is below zero", () => {
    const p = preview({ USD: "-120.50", CAD: "300.00", EUR: "0.00" });
    expect(negativeCashCurrencies(p)).toEqual(["USD -120.50"]);
    expect(negativeCashWarning(p)).toMatch(/post-trade cash is negative \(USD -120.50\)/);
  });
  it("shows nothing when every currency is at or above zero", () => {
    expect(negativeCashWarning(preview({ USD: "0", CAD: "10.00" }))).toBeUndefined();
  });
});
