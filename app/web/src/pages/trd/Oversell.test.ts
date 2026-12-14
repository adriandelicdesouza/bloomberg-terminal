import { describe, expect, it } from "vitest";
import { clientErrors, oversellMessage } from "./TrdPage";

describe("SELL oversell guardrail", () => {
  it("allows a sell up to and equal to the held quantity", () => {
    expect(oversellMessage("100", "100")).toBeUndefined();
    expect(oversellMessage("99.5", "100")).toBeUndefined();
  });
  it("warns when the sell exceeds the held quantity", () => {
    expect(oversellMessage("100.5", "100")).toMatch(/Exceeds held quantity 100/);
    expect(oversellMessage("1,000", "999")).toBeUndefined(); // malformed commas in qty are not a decimal
  });
  it("does nothing when the held quantity is unknown or the qty is blank", () => {
    expect(oversellMessage("5", null)).toBeUndefined();
    expect(oversellMessage("", "100")).toBeUndefined();
  });
  it("blocks booking a SELL above the held quantity in clientErrors", () => {
    const base = { side: "SELL", price: "1", qty: "150" } as never;
    expect(clientErrors(base, "100").qty).toMatch(/Exceeds/);
    expect(clientErrors({ ...(base as object), side: "BUY" } as never, "100").qty).toBeUndefined();
  });
});
