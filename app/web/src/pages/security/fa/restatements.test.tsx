// Render tests for the FA restatement badges and the XBRL Restatements panel. Fixtures are SAMPLE DATA.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Val } from "../../../api/val";
import { FaView, restatementTip } from "./FaPage";
import type { RestatementCell, RestatementItem, Restatements, Statements } from "../types";

const html = (el: React.ReactElement) => renderToStaticMarkup(el);

const cell: RestatementCell = {
  prior_value: "1000000000",
  new_value: "1200000000",
  delta: "200000000",
  pct_change: "20.0000",
  sign_flip: false,
  material: true,
  prior: { accession: "0000555555-25-000001", form: "10-K", filed_date: "2025-02-01", url: "https://www.sec.gov/a" },
  new: { accession: "0000555555-25-000002", form: "10-K/A", filed_date: "2025-06-01", url: "https://www.sec.gov/b" },
};

const statements = (restatement?: RestatementCell): Val<Statements> => ({
  status: "ok",
  value: {
    status: "ok",
    periods: ["2024-12-31"],
    lines: [
      {
        key: "revenue",
        label: "Revenue",
        statement: "income",
        cells: {
          "2024-12-31": {
            status: "ok",
            value: "1200000000",
            source: "SAMPLE DATA",
            as_of: "2025-06-01",
            filing_url: "https://www.sec.gov/b",
            ...(restatement ? { restatement } : {}),
          },
        },
      },
    ],
    unit: "USD m",
    currency: "USD",
    form: "10-K",
    as_of: "2025-06-01",
  },
  source: "SAMPLE DATA",
  as_of: "2025-06-01",
});

const item: RestatementItem = { ...cell, tag: "us-gaap:Revenues", unit: "USD", period_start: "2024-01-01", period_end: "2024-12-31", source: "SAMPLE DATA", as_of: "2025-06-01" };

const panel = (body: Restatements): Val<Restatements> => ({ status: "ok", value: body, source: "SAMPLE DATA", as_of: "2025-06-01" });

describe("FA restatement badge", () => {
  it("marks a restated cell and keeps its value and filing link", () => {
    const out = html(<FaView period="annual" statements="all" data={statements(cell)} />);
    expect(out).toContain('data-restated="material"');
    expect(out).toContain("R!");
    expect(out).toContain("1,200.00");
    expect(out).toContain('href="https://www.sec.gov/b"');
    expect(out).toContain("10-K/A 0000555555-25-000002");
  });

  it("marks an immaterial revision without the material emphasis", () => {
    const out = html(<FaView period="annual" statements="all" data={statements({ ...cell, material: false })} />);
    expect(out).toContain('data-restated="minor"');
    expect(out).not.toContain("R!");
  });

  it("shows no badge on unrevised cells", () => {
    const out = html(<FaView period="annual" statements="all" data={statements()} />);
    expect(out).not.toContain("data-restated");
  });

  it("tooltip carries prior to new, percent, sign flip and both accessions", () => {
    const tip = restatementTip({ ...cell, sign_flip: true }, (s) => s);
    expect(tip).toContain("Material restatement: 1000000000 → 1200000000");
    expect(tip).toContain("sign flip");
    expect(tip).toContain("0000555555-25-000001");
    expect(tip).toContain("0000555555-25-000002");
    expect(restatementTip({ ...cell, pct_change: null }, (s) => s)).not.toContain("%");
  });
});

describe("XBRL Restatements panel", () => {
  it("lists revisions with counts and filings", () => {
    const out = html(<FaView period="annual" statements="all" data={statements(cell)} restatements={panel({ status: "ok", items: [item], total: 3, material_count: 1 })} />);
    expect(out).toContain("XBRL Restatements");
    expect(out).toContain("1 material of 3 revisions");
    expect(out).toContain("Revenues");
    expect(out).toContain("2024-12-31");
    expect(out).toContain("10-K 2025-02-01 → 10-K/A 2025-06-01");
    expect(out).toContain("material");
  });

  it("shows the empty message when nothing was revised", () => {
    const out = html(<FaView period="annual" statements="all" data={statements()} restatements={panel({ status: "ok", items: [], total: 0, material_count: 0 })} />);
    expect(out).toContain("No restatements found");
  });

  it("shows the reason when the restatements are unavailable", () => {
    const body: Restatements = { status: "unavailable", reason: "no SEC facts stored for this instrument", items: [], total: 0, material_count: 0 };
    const out = html(<FaView period="annual" statements="all" data={statements()} restatements={panel(body)} />);
    expect(out).toContain("no SEC facts stored for this instrument");
    const down = html(<FaView period="annual" statements="all" data={statements()} restatements={{ status: "unavailable", reason: "SEC fetch disabled" }} />);
    expect(down).toContain("SEC fetch disabled");
  });
});
