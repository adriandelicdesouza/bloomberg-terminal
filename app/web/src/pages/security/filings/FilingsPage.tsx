// FILINGS: stored SEC 10-K, 10-Q and 8-K filings with links to EDGAR (open in a new tab).
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { Val } from "../../../api/val";
import { cssVar } from "../../../theme/tokens";
import type { PageProps } from "../../../codes/registry";
import { DataTable, Panel, type Column } from "../../../design";
import { date } from "../../../format";
import { fetchSec, ONE_HOUR, panelState, useSecData, useSecurityId } from "../common";

export interface DiffCounts {
  added_count: number;
  removed_count: number;
  unchanged_count: number;
}
/** Per-section counts from GET /api/fa/{id}/filings, keyed by risk_factors and mdna. */
export type DiffSummary = Record<string, DiffCounts>;

export interface FilingWire {
  form: Val<string>;
  filed: Val<string>;
  period_end: Val<string>;
  accession: Val<string>;
  filing_url?: string | null;
  diff_summary?: DiffSummary | null;
}

export interface DiffSection extends DiffCounts {
  section: string;
  accession: string;
  form: string;
  filed: string | null;
  prior_accession: string;
  prior_form: string;
  prior_filed: string | null;
  source: string;
  as_of: string | null;
  added?: string[];
  removed?: string[];
}
/** GET /api/fa/{id}/filings/{accession}/diff. */
export interface FilingDiffBody {
  status?: string;
  reason?: string | null;
  as_of?: string | null;
  sections: DiffSection[];
}

const SECTION_LABEL: Record<string, string> = { risk_factors: "Item 1A Risk Factors", mdna: "MD&A" };
const SECTION_SHORT: Record<string, string> = { risk_factors: "1A", mdna: "MD&A" };
const SECTION_ORDER = ["risk_factors", "mdna"];

/** "1A +2/-1 · MD&A +0/-3", counts as reported by the API (no browser maths). */
export function diffSummaryText(s: DiffSummary | null | undefined): string {
  if (!s) return "";
  return SECTION_ORDER.flatMap((k) => {
    const c = s[k];
    return c ? [`${SECTION_SHORT[k]} +${c.added_count}/-${c.removed_count}`] : [];
  }).join(" · ");
}
export interface FilingsBody {
  status?: string;
  reason?: string | null;
  as_of?: string | null;
  rows: FilingWire[];
}

const plain = (s: string) => s;

/** Only http(s) addresses are followed. */
export function edgarHref(url: string | null | undefined): string | undefined {
  return url && /^https?:\/\//.test(url) ? url : undefined;
}

export const FILING_COLUMNS: Column<FilingWire>[] = [
  { key: "form", label: "Form", field: (r) => r.form, format: plain, align: "left", colour: "none", link: (r) => edgarHref(r.filing_url), newTab: true },
  { key: "filed", label: "Filed", field: (r) => r.filed, format: date },
  { key: "period", label: "Period end", field: (r) => r.period_end, format: date },
  { key: "accession", label: "Accession", field: (r) => r.accession, format: plain, align: "left", colour: "none", link: (r) => edgarHref(r.filing_url), newTab: true },
];

const muted = { color: cssVar("text.secondary"), margin: "4px 8px" } as const;

function Paragraphs({ items, sign, token }: { items: string[]; sign: "+" | "-"; token: "text.up" | "text.down" }) {
  return (
    <ul style={{ listStyle: "none", margin: "0 8px", padding: 0 }}>
      {items.map((p, i) => (
        <li key={i} data-diff={sign === "+" ? "added" : "removed"} style={{ color: cssVar(token), padding: "2px 0", whiteSpace: "pre-wrap" }}>
          {sign} {p}
        </li>
      ))}
    </ul>
  );
}

/** The Section Diff drawer: Item 1A and MD&A paragraphs added and removed against the prior filing. */
export function FilingDiffDrawer({ accession, diff, onClose }: { accession: string; diff?: Val<FilingDiffBody>; onClose: () => void }) {
  const body = diff && (diff.status === "ok" || diff.status === "stale") ? diff.value : undefined;
  const sections = body && body.status !== "unavailable" ? body.sections ?? [] : [];
  const reason = diff === undefined ? undefined : body === undefined ? (diff.status === "ok" || diff.status === "stale" ? undefined : diff.reason) : body.status === "unavailable" ? body.reason : undefined;
  const unavailable = diff !== undefined && (reason !== undefined || sections.length === 0);
  return (
    <Panel title={`Section Diff · ${accession}`} state={diff === undefined ? { kind: "loading" } : { kind: "default" }}>
      <aside aria-label="Filing section diff" data-testid="filing-diff-drawer">
        <button type="button" onClick={onClose} aria-label="Close diff" style={{ float: "right", margin: "4px 8px" }}>
          Close
        </button>
        {unavailable && (
          <p role="status" style={muted}>
            Diff unavailable: {reason ?? "no section diff stored for this filing"}
          </p>
        )}
        {SECTION_ORDER.map((key) => {
          const s = sections.find((x) => x.section === key);
          if (!s) return null;
          const added = Array.isArray(s.added) ? s.added : [];
          const removed = Array.isArray(s.removed) ? s.removed : [];
          return (
            <section key={key} data-section={key}>
              <h3 style={{ margin: "8px 8px 0", color: cssVar("text.label") }}>{SECTION_LABEL[key]}</h3>
              <p style={muted}>
                {s.prior_form} {s.prior_accession} ({s.prior_filed ?? "n/a"}) → {s.form} {s.accession} ({s.filed ?? "n/a"}) · {s.unchanged_count} unchanged · source {s.source} · as of {s.as_of ?? "n/a"}
              </p>
              {added.length === 0 && removed.length === 0 && <p style={muted}>No paragraph changes</p>}
              <Paragraphs items={added} sign="+" token="text.up" />
              <Paragraphs items={removed} sign="-" token="text.down" />
            </section>
          );
        })}
      </aside>
    </Panel>
  );
}

export interface FilingsViewProps {
  data?: Val<FilingsBody>;
  selectedAccession?: string | null;
  diff?: Val<FilingDiffBody>;
  onSelectDiff?: (accession: string) => void;
  onCloseDiff?: () => void;
}

export function FilingsView({ data, selectedAccession, diff, onSelectDiff, onCloseDiff }: FilingsViewProps) {
  const body = data && (data.status === "ok" || data.status === "stale") ? data.value : undefined;
  const accessionOf = (r: FilingWire) => (r.accession.status === "ok" || r.accession.status === "stale" ? r.accession.value : "");
  const columns: Column<FilingWire>[] = [
    ...FILING_COLUMNS,
    {
      key: "section_diff",
      label: "Section Diff",
      align: "left",
      colour: "none",
      field: (r) => {
        const text = diffSummaryText(r.diff_summary);
        return text ? { status: "ok", value: text, source: "SEC EDGAR filing text (paragraph diff)", as_of: "" } : { status: "unavailable", reason: "no section diff stored" };
      },
      format: plain,
      render: (r) =>
        r.diff_summary && Object.keys(r.diff_summary).length > 0 ? (
          <span>
            {diffSummaryText(r.diff_summary)}{" "}
            <button type="button" onClick={() => onSelectDiff?.(accessionOf(r))}>
              View Diff
            </button>
          </span>
        ) : null,
    },
  ];
  return (
    <>
      <Panel title="SEC Filings · 10-K, 10-Q, 8-K · EDGAR" state={panelState(data)}>
        <DataTable columns={columns} rows={body?.rows ?? []} caption="SEC filings" rowNumberStart={11} emptyMessage="No filings stored" />
      </Panel>
      {selectedAccession && <FilingDiffDrawer accession={selectedAccession} diff={diff} onClose={() => onCloseDiff?.()} />}
    </>
  );
}

export default function FilingsPage({ route }: PageProps) {
  const id = useSecurityId(route.kind === "security" ? route.sec : "");
  const data = useSecData<FilingsBody>(id, "filings", (i) => `/api/fa/${i}/filings`, ONE_HOUR);
  const [selected, setSelected] = useState<string | null>(null);
  const found = id.kind === "found" ? id.id : null;
  const q = useQuery({
    queryKey: ["filing-diff", found, selected],
    queryFn: () => fetchSec<FilingDiffBody>(`/api/fa/${found}/filings/${encodeURIComponent(selected ?? "")}/diff`),
    enabled: found !== null && selected !== null,
    staleTime: ONE_HOUR,
  });
  return <FilingsView data={data} selectedAccession={selected} diff={q.data} onSelectDiff={setSelected} onCloseDiff={() => setSelected(null)} />;
}
