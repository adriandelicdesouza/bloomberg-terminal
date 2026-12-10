// DCF page pieces: undo and redo rules, sensitivity variants, the input grid, and the charts.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Val } from "../../../api/val";
import { canRedo, canUndo, commit, redo, startHistory, undo, withoutKey } from "./history";
import { InputGrid } from "./InputGrid";
import { fmt, sensitivityRows, sensitivityVariants, variantId } from "./sensitivity";
import { BeliefBand, Tornado } from "./Visuals";
import type { Belief, WhatIfInput } from "../types";

const html = (el: React.ReactElement) => renderToStaticMarkup(el);
const ok = (value: string): Val<string> => ({ status: "ok", value, source: "t", as_of: "x" });

describe("DCF edit history", () => {
  it("undo returns to the previous state and redo goes forward again", () => {
    let h = startHistory({});
    h = commit(h, { wacc: "0.085" });
    h = commit(h, { wacc: "0.09" });
    expect(h.present).toEqual({ wacc: "0.09" });
    h = undo(h);
    expect(h.present).toEqual({ wacc: "0.085" });
    expect(canRedo(h)).toBe(true);
    h = redo(h);
    expect(h.present).toEqual({ wacc: "0.09" });
  });

  it("a change to a new value clears the redo branch", () => {
    let h = commit(startHistory({}), { g: "0.02" });
    h = undo(h);
    h = commit(h, { g: "0.03" });
    expect(canRedo(h)).toBe(false);
  });

  it("does not record a no-op, and undo at the start is a no-op", () => {
    const h = commit(startHistory({ g: "0.02" }), { g: "0.02" });
    expect(canUndo(h)).toBe(false);
    expect(undo(h)).toBe(h);
  });

  it("removing a key is one undoable step (reset to filed)", () => {
    let h = commit(startHistory({}), { g: "0.03", wacc: "0.09" });
    h = commit(h, withoutKey(h.present, "g"));
    expect(h.present).toEqual({ wacc: "0.09" });
    expect(undo(h).present).toEqual({ g: "0.03", wacc: "0.09" });
  });
});

describe("DCF sensitivity variants", () => {
  const inputs: WhatIfInput[] = [
    { key: "wacc", label: "WACC", value: "0.10", unit: "pct" },
    { key: "g", label: "Growth", value: "0.02", unit: "pct" },
    { key: "fy", label: "First year", value: "2027", unit: "year" },
  ];

  it("moves each numeric input down and up by the step, and leaves years alone", () => {
    const v = sensitivityVariants(inputs, { wacc: "0.10", g: "0.02", fy: "2027" }, 0.1);
    expect(v.map((x) => `${x.key}:${x.side}`)).toEqual(["wacc:low", "wacc:high", "g:low", "g:high"]);
    expect(v[0]?.values.wacc).toBe("0.09");
    expect(v[1]?.values.wacc).toBe("0.11");
    expect(v[0]?.values.fy).toBe("2027");
  });

  it("formats decimals so they pass the shape check, without trailing zeros", () => {
    expect(fmt(0.09)).toBe("0.09");
    expect(fmt(0.1 * 0.9)).toBe("0.09");
    expect(fmt(2)).toBe("2");
    expect(fmt(-0)).toBe("0");
  });

  it("groups the two sides of each input into one row, in input order", () => {
    const v = sensitivityVariants(inputs, { wacc: "0.10", g: "0.02", fy: "2027" }, 0.1);
    const values = new Map(v.map((x, i) => [variantId(x), String(100 + i)]));
    const rows = sensitivityRows(v, values);
    expect(rows.map((r) => r.key)).toEqual(["wacc", "g"]);
    expect(rows[0]).toEqual({ key: "wacc", label: "WACC", low: "100", high: "101" });
  });
});

describe("DCF charts draw what the API returned", () => {
  const belief: Val<Belief> = {
    status: "ok",
    value: {
      p10: ok("80"),
      p50: ok("100"),
      p90: ok("130"),
      price: ok("95"),
      fair_value: ok("101"),
      draws: "3000",
      run_at: "2026-12-10",
    },
    source: "t",
    as_of: "x",
  };

  it("draws the belief band with the what-if value and the market price", () => {
    const out = html(<BeliefBand belief={belief} fairValue={ok("104")} />);
    expect(out).toContain("belief-p10-p90");
    expect(out).toContain("whatif-fv");
    expect(out).toContain("market-price");
    expect(out).toContain("Band from the stored run of 2026-12-10");
  });

  it("says why the band is missing when there is no stored run", () => {
    const out = html(<BeliefBand belief={{ status: "unavailable", reason: "no stored belief run" }} />);
    expect(out).toContain("Belief band unavailable: no stored belief run");
    expect(out).not.toContain("<svg");
  });

  it("tells the user to run the sensitivity before there are bars", () => {
    expect(html(<Tornado rows={[]} />)).toContain("Run the sensitivity");
  });

  it("draws one bar per input and marks this what-if", () => {
    const out = html(
      <Tornado
        rows={[
          { key: "wacc", label: "WACC", low: "120", high: "90" },
          { key: "g", label: "Growth", low: "101", high: "104" },
        ]}
        base="100"
      />,
    );
    expect(out).toContain("tornado-wacc");
    expect(out).toContain("tornado-g");
    expect(out).toContain("tornado-base");
    // Largest swing first: WACC (30) before Growth (3).
    expect(out.indexOf("tornado-wacc")).toBeLessThan(out.indexOf("tornado-g"));
  });
});

describe("DCF input grid", () => {
  const inputs: WhatIfInput[] = [{ key: "wacc", label: "WACC", value: "0.10", unit: "pct" }];

  it("shows the filed value beside the value in use, with a reset that is off until edited", () => {
    const out = html(<InputGrid inputs={inputs} values={{ wacc: "0.12" }} edited={{}} onChange={() => undefined} onReset={() => undefined} />);
    expect(out).toContain("0.12");
    expect(out).toContain(">0.10<");
    expect(out).toMatch(/<button[^>]*disabled=""[^>]*>Reset<\/button>/);
  });

  it("marks an invalid value and says what is expected", () => {
    const out = html(<InputGrid inputs={inputs} values={{ wacc: "8.5%" }} edited={{ wacc: true }} onChange={() => undefined} onReset={() => undefined} />);
    expect(out).toContain('aria-invalid="true"');
    expect(out).toContain("Enter a decimal number");
    expect(out).not.toMatch(/<button[^>]*disabled=""[^>]*>Reset<\/button>/);
  });
});
