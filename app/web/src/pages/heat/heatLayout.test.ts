import { describe, expect, it } from "vitest";

import { colourFor, groupedSquarify, squarify, UNAVAILABLE_COLOUR } from "./heatLayout";

const BOX = { x: 0, y: 0, w: 1000, h: 1000 };

describe("squarify", () => {
  it("areas are proportional to value and fill the box", () => {
    const items = [
      { id: "a", weight: 5 },
      { id: "b", weight: 3 },
      { id: "c", weight: 2 },
      { id: "d", weight: 1 },
    ];
    const rects = squarify(items, BOX);
    const total = rects.reduce((s, r) => s + r.w * r.h, 0);
    expect(total).toBeCloseTo(1000 * 1000, 3);
    const byId = new Map(rects.map((r) => [r.id, r.w * r.h]));
    expect((byId.get("a") ?? 0) / (byId.get("d") ?? 1)).toBeCloseTo(5, 6);
  });

  it("every rectangle stays inside the box", () => {
    const items = Array.from({ length: 60 }, (_, i) => ({ id: `s${i}`, weight: (i % 7) + 1 }));
    for (const r of squarify(items, BOX)) {
      expect(r.x).toBeGreaterThanOrEqual(-1e-9);
      expect(r.y).toBeGreaterThanOrEqual(-1e-9);
      expect(r.x + r.w).toBeLessThanOrEqual(1000 + 1e-6);
      expect(r.y + r.h).toBeLessThanOrEqual(1000 + 1e-6);
    }
  });

  it("drops items without a positive finite value instead of drawing them as zero", () => {
    const rects = squarify(
      [
        { id: "ok", weight: 10 },
        { id: "zero", weight: 0 },
        { id: "nan", weight: Number.NaN },
      ],
      BOX,
    );
    expect(rects.map((r) => r.id)).toEqual(["ok"]);
  });

  it("returns nothing for an empty box", () => {
    expect(squarify([{ id: "a", weight: 1 }], { x: 0, y: 0, w: 0, h: 10 })).toEqual([]);
  });
});

describe("groupedSquarify", () => {
  it("lays items inside their group rectangle", () => {
    const { groups, items } = groupedSquarify(
      [
        { key: "Tech", items: [{ id: "AAPL", weight: 3 }, { id: "MSFT", weight: 2 }] },
        { key: "Energy", items: [{ id: "XOM", weight: 1 }] },
      ],
      BOX,
    );
    expect(groups.map((g) => g.id).sort()).toEqual(["Energy", "Tech"]);
    const tech = groups.find((g) => g.id === "Tech") ?? { x: 0, y: 0, w: 0, h: 0 };
    for (const r of items.filter((i) => ["AAPL", "MSFT"].includes(i.id))) {
      expect(r.x).toBeGreaterThanOrEqual(tech.x - 1e-6);
      expect(r.y).toBeGreaterThanOrEqual(tech.y - 1e-6);
      expect(r.x + r.w).toBeLessThanOrEqual(tech.x + tech.w + 1e-6);
      expect(r.y + r.h).toBeLessThanOrEqual(tech.y + tech.h + 1e-6);
    }
  });
});

describe("colourFor", () => {
  it("unavailable change is grey, not a colour for zero", () => {
    expect(colourFor(null)).toBe(UNAVAILABLE_COLOUR);
  });
  it("up is green-ish, down is red-ish, flat is neutral", () => {
    const up = (colourFor(2).match(/\d+/g) ?? []).map(Number);
    const down = (colourFor(-2).match(/\d+/g) ?? []).map(Number);
    expect(up[1] ?? 0).toBeGreaterThan(up[0] ?? 0);
    expect(down[0] ?? 0).toBeGreaterThan(down[1] ?? 0);
    expect(colourFor(0)).toBe("rgb(42, 42, 42)");
  });
});
