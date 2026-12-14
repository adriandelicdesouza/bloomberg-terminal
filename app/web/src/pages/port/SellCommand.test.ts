import { describe, expect, it } from "vitest";
import { initialFormFromQuery } from "../trd/TrdPage";
import { sellCommand, type Holding } from "./PortViews";

const row = (over: Partial<Holding>): Holding =>
  ({ link: "AAPL", qty: "25", last: { status: "ok", value: "190.10" }, ...over }) as unknown as Holding;

describe("PORT one-click Sell", () => {
  it("builds a SELL route with the full held long and the mark as price", () => {
    const cmd = sellCommand(row({}));
    expect(cmd).toBe("TRD?side=SELL&instrument=AAPL&qty=25&price=190.10");
    const form = initialFormFromQuery(cmd.slice("TRD?".length), "2026-12-14");
    expect(form.side).toBe("SELL");
    expect(form.instrument).toBe("AAPL");
    expect(form.qty).toBe("25");
    expect(form.price).toBe("190.10");
  });
  it("omits price when the mark is not ok", () => {
    expect(sellCommand(row({ last: { status: "unavailable", reason: "no price" } as never }))).not.toContain("price=");
  });
  it("gives no sell route for a short or zero position", () => {
    expect(sellCommand(row({ qty: "-5" }))).toBe("TRD");
    expect(sellCommand(row({ qty: "0" }))).toBe("TRD");
  });
});
