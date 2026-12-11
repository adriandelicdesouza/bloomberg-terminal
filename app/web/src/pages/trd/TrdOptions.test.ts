import { describe, expect, it } from "vitest";

import { bookingBody, DEFAULT_FEE_PER_CONTRACT, emptyForm } from "./TrdPage";

const today = "2026-12-11";

describe("option booking body", () => {
  it("sends the contract fields and no fees field for an option", () => {
    const form = {
      ...emptyForm(today),
      side: "BUY" as const,
      qty: "2",
      price: "3.50",
      underlying: "aapl",
      right: "CALL" as const,
      strike: "200",
      expiry: "2027-01-15",
      style: "American" as const,
    };
    const body = bookingBody(form, 42, "", true);
    expect(body.option).toEqual({
      underlying: "AAPL",
      right: "call",
      strike: "200",
      expiry: "2027-01-15",
      style: "American",
      multiplier: 100,
      fee_per_contract: DEFAULT_FEE_PER_CONTRACT,
    });
    expect(body.fees).toBeUndefined();
    expect(JSON.parse(JSON.stringify(body))).not.toHaveProperty("fees");
    expect(body.quantity).toBe("2");
  });

  it("keeps the equity body unchanged", () => {
    const form = { ...emptyForm(today), qty: "10", price: "100", fees: "1" };
    const body = bookingBody(form, 7, "");
    expect(body).not.toHaveProperty("option");
    expect(body.fees).toBe("1");
  });

  it("maps a put and an edited fee per contract", () => {
    const form = {
      ...emptyForm(today),
      qty: "1",
      price: "1",
      right: "PUT" as const,
      fee_per_contract: "0.75",
    };
    const body = bookingBody(form, 7, "", true);
    expect(body.option?.right).toBe("put");
    expect(body.option?.fee_per_contract).toBe("0.75");
  });
});
