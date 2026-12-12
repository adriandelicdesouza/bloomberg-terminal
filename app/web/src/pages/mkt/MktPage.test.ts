import { describe, expect, it } from "vitest";

import type { MoverRow } from "../../api/schema.gen";
import { moverRowMap } from "./MktPage";

describe("MKT row numbers (issue 602)", () => {
  it("maps 21.. to each mover's GP page", () => {
    const rows = [{ symbol: "NVDA" }, { symbol: "TSLA" }] as MoverRow[];
    const m = moverRowMap(rows);
    expect(m[21]).toEqual({ kind: "nav", route: { kind: "security", sec: "NVDA", func: "GP", query: "" } });
    expect(m[22]).toMatchObject({ route: { sec: "TSLA" } });
    expect(m[11]).toBeUndefined();
  });
});
