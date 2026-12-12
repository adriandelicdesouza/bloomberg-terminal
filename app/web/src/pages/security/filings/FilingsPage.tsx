// FILINGS: stored SEC 10-K, 10-Q and 8-K filings with links to EDGAR (open in a new tab).
import type { Val } from "../../../api/val";
import type { PageProps } from "../../../codes/registry";
import { DataTable, Panel, type Column } from "../../../design";
import { date } from "../../../format";
import { ONE_HOUR, panelState, useSecData, useSecurityId } from "../common";

export interface FilingWire {
  form: Val<string>;
  filed: Val<string>;
  period_end: Val<string>;
  accession: Val<string>;
  filing_url?: string | null;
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

export function FilingsView({ data }: { data?: Val<FilingsBody> }) {
  const body = data && (data.status === "ok" || data.status === "stale") ? data.value : undefined;
  return (
    <Panel title="SEC Filings · 10-K, 10-Q, 8-K · EDGAR" state={panelState(data)}>
      <DataTable columns={FILING_COLUMNS} rows={body?.rows ?? []} caption="SEC filings" rowNumberStart={11} emptyMessage="No filings stored" />
    </Panel>
  );
}

export default function FilingsPage({ route }: PageProps) {
  const id = useSecurityId(route.kind === "security" ? route.sec : "");
  const data = useSecData<FilingsBody>(id, "filings", (i) => `/api/fa/${i}/filings`, ONE_HOUR);
  return <FilingsView data={data} />;
}
