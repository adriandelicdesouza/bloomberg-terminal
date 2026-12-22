// VAL valuation UX: sensitivity grid, range line, WACC breakdown and their states
// (docs/design/valuation-ux.md). Rendered statically, like the other security page tests.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Val } from "../../../api/val";
import { SensitivityView, isBaseCell, sensitivityRange, type SensitivityBody } from "./SensitivityPanel";
import { ValView } from "./ValPage";
import type { Draft, ValLatest } from "../types";
import { WaccView, waccRows, type WaccBody } from "./WaccPanel";

const html = (el: React.ReactElement) => renderToStaticMarkup(el);

const cell = (value: string): Val<string> => ({ status: "ok", value, source: "erp_engine", as_of: "2026-12-08" });

const grid: SensitivityBody = {
  wacc: ["7.50", "8.00"],
  terminal_growth: ["2.50", "3.00"],
  cells: [
    [cell("231.40"), cell("250.10")],
    [cell("205.00"), { status: "unavailable", reason: "engine refused these inputs" }],
  ],
  range_low: "205.00",
  range_high: "250.10",
  base_wacc: "8.00",
  base_terminal_growth: "3.00",
  as_of: "2026-12-08",
};

const sens: Val<SensitivityBody> = { status: "ok", value: grid, source: "erp_engine", as_of: "2026-12-08" };

describe("sensitivity grid", () => {
  it("renders every cell with price formatting, source and as-of in the caption", () => {
    const out = html(<SensitivityView sens={sens} />);
    expect(out).toContain("231.40");
    expect(out).toContain("250.10");
    expect(out).toContain("205.00");
    expect(out).toContain("Source erp_engine");
    expect(out).toContain("as of 2026-12-08");
    expect(out).toContain("2.50%");
    expect(out).toContain("7.50%");
  });

  it("shows n/a for a refused cell, with the reason on hover", () => {
    const out = html(<SensitivityView sens={sens} />);
    expect(out).toContain("n/a");
    expect(out).toContain("engine refused these inputs");
  });

  it("marks the base cell", () => {
    expect(html(<SensitivityView sens={sens} />)).toContain("outline:1px solid");
  });

  it("shows loading, unavailable and error states with the API reason", () => {
    expect(html(<SensitivityView />)).toContain("Sensitivity");
    const down: Val<SensitivityBody> = { status: "unavailable", reason: "No valuation run for AAPL yet" };
    expect(html(<SensitivityView sens={down} />)).toContain("No valuation run for AAPL yet");
    const warming: Val<SensitivityBody> = { status: "warming_up", reason: "grid still running" };
    expect(html(<SensitivityView sens={warming} />)).toContain("grid still running");
  });

  it("takes the range from the API values, not from the browser", () => {
    expect(sensitivityRange(grid)).toEqual({ lo: "205.00", hi: "250.10" });
    expect(sensitivityRange({ ...grid, range_low: null, range_high: null })).toBeNull();
  });

  it("marks a stale grid and still shows its values", () => {
    const stale: Val<SensitivityBody> = { status: "stale", value: grid, source: "erp_engine", as_of: "2026-12-01", reason: "run is old" };
    const out = html(<SensitivityView sens={stale} />);
    expect(out).toContain("231.40");
    expect(out).toContain("as of 2026-12-08");
  });
});

describe("WACC breakdown", () => {
  const body: WaccBody = {
    as_of: "2026-12-08",
    inputs: [
      { key: "risk_free", label: "Risk-free rate", value: "0.0425", unit: "pct" },
      { key: "beta", label: "Beta (adjusted)", value: "1.12", unit: "x" },
      { key: "erp", label: "Equity risk premium", value: "0.05", unit: "pct" },
      { key: "growth", label: "Year-1 revenue growth", value: "0.07", unit: "pct" },
    ],
  };

  it("lists WACC inputs in fixed order, shifting fractions to percent for display", () => {
    const rows = waccRows(body, "whatif defaults");
    const [first, second] = rows;
    expect(rows.map((r) => r.label)).toEqual(["Risk-free rate", "Beta (adjusted)", "Equity risk premium"]);
    expect(first?.value).toBe("4.2500%");
    expect(second?.value).toBe("1.12");
    expect(first?.source).toBe("whatif defaults");
    expect(first?.as_of).toBe("2026-12-08");
  });

  it("renders the table and states", () => {
    const out = html(<WaccView wacc={{ status: "ok", value: body, source: "whatif defaults", as_of: "2026-12-08" }} />);
    expect(out).toContain("WACC breakdown");
    expect(out).toContain("Risk-free rate");
    expect(out).toContain("4.2500%");
    const down: Val<WaccBody> = { status: "unavailable", reason: "no inputs" };
    expect(html(<WaccView wacc={down} />)).toContain("no inputs");
  });
});

// The Fair Value panel shows its body only once the latest run has loaded.
const okLatest: Val<ValLatest> = {
  status: "ok",
  value: { rows: [], run_id: "1", prior_run_id: null, engine_version: "t", as_of: "2026-12-08" } as unknown as ValLatest,
  source: "erp_engine",
  as_of: "2026-12-08",
};

describe("ValView valuation summary", () => {
  it("shows the sensitivity range with its source and as-of on the fair value panel", () => {
    const out = html(<ValView latest={okLatest} sensitivity={sens} />);
    expect(out).toContain("Sensitivity range");
    expect(out).toContain("205.00");
    expect(out).toContain("250.10");
  });

  it("does not show a range line when the grid has no ok cells", () => {
    const empty: Val<SensitivityBody> = { status: "ok", value: { ...grid, range_low: null, range_high: null }, source: "erp_engine", as_of: "x" };
    expect(html(<ValView latest={okLatest} sensitivity={empty} />)).not.toContain("Sensitivity range");
  });
});

describe("sensitivity accessibility and layout (valuation-ux-2)", () => {
  it("gives row and column headers a scope and reads the refused reason as text", () => {
    const out = html(<SensitivityView sens={sens} />);
    expect(out).toContain('scope="col"');
    expect(out).toContain('scope="row"');
    // The reason is in the DOM for screen readers, not only in a hover title.
    expect(out).toContain(": engine refused these inputs");
  });

  it("names the base case in text, not only by colour", () => {
    expect(html(<SensitivityView sens={sens} />)).toContain("(base case)");
  });

  it("explains n/a cells in visible text and says the table is bold and outlined", () => {
    const out = html(<SensitivityView sens={sens} />);
    expect(out).toContain("n/a: no value for that cell");
    expect(out).toContain("Base case is bold and outlined");
  });

  it("matches the base cell by number, so 8 and 8.00 agree", () => {
    expect(isBaseCell(grid, "8", "3")).toBe(true);
    expect(isBaseCell(grid, "7.50", "3.00")).toBe(false);
  });

  it("does not clip the grid with overflow hidden", () => {
    expect(html(<SensitivityView sens={sens} />)).not.toContain("overflow-x:hidden");
  });
});

describe("ValView stale and layout states", () => {
  it("shows the source and as-of of a stale sensitivity grid in the range line, not n/a", () => {
    const stale: Val<SensitivityBody> = { status: "stale", value: grid, source: "erp_engine", as_of: "2026-12-01", reason: "run is old" };
    const out = html(<ValView latest={okLatest} sensitivity={stale} />);
    expect(out).toContain("Sensitivity range");
    expect(out).toContain("as of 2026-12-01");
    expect(out).not.toContain("source n/a");
  });

  it("stacks the two columns at phone width instead of fixing two tracks", () => {
    const out = html(<ValView latest={okLatest} />);
    expect(out).toContain("auto-fit");
    expect(out).not.toContain("repeat(2, minmax(0, 1fr))");
  });

  it("explains a failed narrative check in visible text", () => {
    const draft: Val<Draft> = {
      status: "ok",
      value: { text: "Fair value is up.", model: "m", created_at: "2026-12-08", check_failed: true } as unknown as Draft,
      source: "ai",
      as_of: "2026-12-08",
    };
    expect(html(<ValView draft={draft} />)).toContain("figures in this draft do not match tool results");
  });
});
