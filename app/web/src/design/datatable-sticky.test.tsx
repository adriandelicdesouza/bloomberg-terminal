// Table headers stay visible while scrolling by default; the option chain turns it off.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { DataTable } from "./DataTable";
import type { Column } from "./DataTable";

type Row = { name: string };
const columns: Column<Row>[] = [{ key: "name", label: "Name", field: (r) => ({ status: "ok", value: r.name, source: "t", as_of: "x" }), format: (s) => s }];
const rows: Row[] = [{ name: "AAPL" }];

describe("DataTable header freeze", () => {
  it("sticks the header row by default", () => {
    const out = renderToStaticMarkup(<DataTable columns={columns} rows={rows} caption="t" />);
    expect(out).toContain("position:sticky");
    expect(out).toContain("--frozen-h");
    // The wrapper must not clip the sticky row.
    expect(out).not.toContain("overflow-x:auto");
  });

  it("can be turned off for the option chain", () => {
    const out = renderToStaticMarkup(<DataTable columns={columns} rows={rows} caption="t" stickyHeader={false} />);
    expect(out).not.toContain("position:sticky");
    expect(out).toContain("overflow-x:auto");
  });
});
