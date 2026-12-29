// Render tests for the FILINGS Section Diff column and drawer. Fixtures are SAMPLE DATA.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Val } from "../../../api/val";
import { diffSummaryText, FilingsView, type DiffSection, type FilingDiffBody, type FilingsBody, type FilingWire } from "./FilingsPage";

const html = (el: React.ReactElement) => renderToStaticMarkup(el);
const v = (value: string): Val<string> => ({ status: "ok", value, source: "SAMPLE DATA", as_of: "2025-06-01" });

const row = (accession: string, diff_summary?: FilingWire["diff_summary"]): FilingWire => ({
  form: v("10-K"),
  filed: v("2025-02-01"),
  period_end: v("2024-12-31"),
  accession: v(accession),
  filing_url: "https://www.sec.gov/a",
  ...(diff_summary ? { diff_summary } : {}),
});

const filings = (rows: FilingWire[]): Val<FilingsBody> => ({
  status: "ok",
  value: { status: "ok", rows, as_of: "2025-06-01" },
  source: "SAMPLE DATA",
  as_of: "2025-06-01",
});

const summary = {
  risk_factors: { added_count: 2, removed_count: 1, unchanged_count: 40 },
  mdna: { added_count: 0, removed_count: 3, unchanged_count: 25 },
};

const section = (key: string, extra: Partial<DiffSection> = {}): DiffSection => ({
  section: key,
  accession: "0000555555-25-000002",
  form: "10-K",
  filed: "2025-02-01",
  prior_accession: "0000555555-24-000001",
  prior_form: "10-K",
  prior_filed: "2024-02-01",
  added_count: 1,
  removed_count: 1,
  unchanged_count: 7,
  source: "SEC EDGAR filing text (paragraph diff)",
  as_of: "2025-06-01",
  added: ["New cyber risk paragraph."],
  removed: ["Old supplier paragraph."],
  ...extra,
});

const diff = (body: FilingDiffBody): Val<FilingDiffBody> => ({ status: "ok", value: body, source: "SAMPLE DATA", as_of: "2025-06-01" });

describe("FILINGS Section Diff column", () => {
  it("shows added and removed counts and a View Diff button only where a summary exists", () => {
    const out = html(<FilingsView data={filings([row("0000555555-25-000002", summary), row("0000555555-24-000001")])} />);
    expect(out).toContain("Section Diff");
    expect(out).toContain("1A +2/-1");
    expect(out).toContain("MD&amp;A +0/-3");
    expect(out.match(/View Diff/g)).toHaveLength(1);
  });

  it("formats the summary text and tolerates a missing summary", () => {
    expect(diffSummaryText(summary)).toBe("1A +2/-1 · MD&A +0/-3");
    expect(diffSummaryText(undefined)).toBe("");
  });

  it("keeps the existing columns and links", () => {
    const out = html(<FilingsView data={filings([row("0000555555-25-000002")])} />);
    expect(out).toContain("Accession");
    expect(out).toContain('href="https://www.sec.gov/a"');
    expect(out).not.toContain("View Diff");
    expect(out).not.toContain("filing-diff-drawer");
  });
});

describe("Filing Section Diff drawer", () => {
  const open = (d?: Val<FilingDiffBody>) => html(<FilingsView data={filings([row("0000555555-25-000002", summary)])} selectedAccession="0000555555-25-000002" diff={d} />);

  it("lists added and removed paragraphs with provenance for both sections", () => {
    const out = open(diff({ status: "ok", sections: [section("risk_factors"), section("mdna", { added: ["New liquidity paragraph."], removed: [] })] }));
    expect(out).toContain("filing-diff-drawer");
    expect(out).toContain("Item 1A Risk Factors");
    expect(out).toContain("MD&amp;A");
    expect(out).toContain("+ New cyber risk paragraph.");
    expect(out).toContain("- Old supplier paragraph.");
    expect(out).toContain("+ New liquidity paragraph.");
    expect(out).toContain("7 unchanged");
    expect(out).toContain("10-K 0000555555-24-000001 (2024-02-01) → 10-K 0000555555-25-000002 (2025-02-01)");
    expect(out).toContain("SEC EDGAR filing text (paragraph diff)");
    expect(out).toContain("as of 2025-06-01");
    expect(out).toContain("Close");
  });

  it("states when a section has no paragraph changes", () => {
    const out = open(diff({ status: "ok", sections: [section("risk_factors", { added: [], removed: [], added_count: 0, removed_count: 0 })] }));
    expect(out).toContain("No paragraph changes");
  });

  it("says the diff is unavailable, with the reason, when none is stored", () => {
    const body = open(diff({ status: "unavailable", reason: "no section diff stored for filing 0000555555-25-000002", sections: [] }));
    expect(body).toContain("Diff unavailable: no section diff stored for filing 0000555555-25-000002");
    const wrapped = open({ status: "unavailable", reason: "HTTP 500" });
    expect(wrapped).toContain("Diff unavailable: HTTP 500");
    const empty = open(diff({ status: "ok", sections: [] }));
    expect(empty).toContain("Diff unavailable: no section diff stored for this filing");
  });

  it("does not claim a diff while it is still loading", () => {
    expect(open(undefined)).not.toContain("Diff unavailable");
  });
});
