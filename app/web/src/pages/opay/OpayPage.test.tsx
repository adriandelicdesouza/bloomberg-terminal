// OPAY static render and pure helpers. The page posts to /api/opay/payoff; numbers come from the API.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import {
  EMPTY_LEG,
  MAX_LEGS,
  OpayPage,
  plotPoints,
  toRequest,
} from "./OpayPage";
import { legFromItem } from "./OpayPage";

const BLANK = { spot: "", vol: "", days: "", rate: "" };

describe("OPAY", () => {
  it("renders the leg form with one default leg and the calculate control", () => {
    const html = renderToStaticMarkup(<OpayPage />);
    expect(html).toContain("Option payoff at expiry (OPAY)");
    expect(html).toContain("Calculate");
    expect(html).toContain("Leg 1 strike");
    expect(html).not.toContain("Leg 2 strike");
  });

  it("sends typed legs as numbers and leaves spot out when blank", () => {
    expect(toRequest([EMPTY_LEG], BLANK)).toEqual({
      legs: [
        { kind: "call", side: 1, strike: "50", premium: "0.70", quantity: "1" },
      ],
    });
    expect(
      toRequest([{ ...EMPTY_LEG, side: -1, quantity: "2" }], {
        ...BLANK,
        spot: "42.93",
      }),
    ).toEqual({
      legs: [
        {
          kind: "call",
          side: -1,
          strike: "50",
          premium: "0.70",
          quantity: "2",
        },
      ],
      spot: "42.93",
    });
  });

  it("caps the leg count at four", () => {
    expect(MAX_LEGS).toBe(4);
  });

  it("maps rows to plot points without changing the values", () => {
    const points = [
      { x: 0, y: -70 },
      { x: 100, y: 4930 },
    ];
    expect(plotPoints(points, 400, 160)).toBe("0.0,160.0 400.0,0.0");
    expect(plotPoints(points.slice(0, 1), 400, 160)).toBe("");
  });
});

describe("legFromItem", () => {
  it("fills a leg from a stored contract without arithmetic", () => {
    const out = legFromItem({
      symbol: "MNST261218C00050000",
      kind: "call",
      strike: "50",
      expiry: "2026-12-18",
      days: 3,
      mid: "1.25",
      mid_reason: null,
      iv: "0.35",
      as_of: "2026-12-15",
      source: "chain",
    });
    expect(out.leg).toEqual({
      kind: "call",
      side: 1,
      strike: "50",
      premium: "1.25",
      quantity: "1",
    });
    expect(out.inputs).toEqual({ days: "3", vol: "0.35" });
  });

  it("leaves premium blank when no valid mid is stored", () => {
    const out = legFromItem({
      symbol: "X",
      kind: "put",
      strike: "40",
      expiry: "2026-12-18",
      days: 3,
      mid: null,
      mid_reason: "zero bid or ask",
      iv: null,
      as_of: "2026-12-15",
      source: "chain",
    });
    expect(out.leg.premium).toBe("");
    expect(out.inputs.vol).toBe("");
  });
});
