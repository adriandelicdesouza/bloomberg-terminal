import { describe, expect, it } from "vitest";

import { fileNameFrom } from "./ValExport";

describe("VAL export file names", () => {
  it("uses the server's Content-Disposition name", () => {
    expect(fileNameFrom('attachment; filename="AAPL-valuation.pdf"', 5, "pdf")).toBe("AAPL-valuation.pdf");
  });

  it("falls back to the instrument id when the header is missing", () => {
    expect(fileNameFrom(null, 5, "xlsx")).toBe("5-valuation.xlsx");
  });
});
