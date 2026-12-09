// Saved DCF scenarios and filing line items for one equity (docs/spec/frontend/pages/SEC-DCF.md).
// A scenario is saved by the API from a what-if run. Opening one loads its latest inputs into the form.
// Line items are the filing history from /api/val/{id}/inputs/{key}/history, charted per year.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { apiFetch, ApiError, getJson } from "../../../api/client";
import type { Val } from "../../../api/val";
import { LineChart } from "../../../charts";
import { DataTable, Panel, type Column } from "../../../design";
import { money, price } from "../../../format";
import { cssVar } from "../../../theme/tokens";

export interface ScenarioRow {
  id: number;
  name: string;
  latest_version: number | null;
  fair_value: Val<string> | null;
  saved_at: string | null;
}

export interface ScenarioVersion {
  version: number;
  inputs: Record<string, string>;
  result: { fair_value: Val<string> };
  engine_version: string;
  saved_at: string;
}

interface ScenarioDetail {
  id: number;
  name: string;
  versions: ScenarioVersion[];
}

const base = (id: number) => `/api/val/${id}/scenarios`;

/** Saved scenarios of one security: list, open, save a new one, save a new version. */
export function ScenarioPanel({
  instrumentId,
  values,
  openId,
  onOpen,
  onLoad,
}: {
  instrumentId: number;
  values: Record<string, string>;
  openId: number | null;
  onOpen: (scenario: { id: number; name: string } | null) => void;
  /** Called with the open scenario's latest inputs, so the form shows them. */
  onLoad: (inputs: Record<string, string>) => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | undefined>(undefined);
  const list = useQuery({
    queryKey: ["val", "scenarios", instrumentId],
    queryFn: () => getJson<{ rows: ScenarioRow[] }>(base(instrumentId)),
  });
  const detail = useQuery({
    queryKey: ["val", "scenario", instrumentId, openId],
    queryFn: () => getJson<ScenarioDetail>(`${base(instrumentId)}/${openId}`),
    enabled: openId !== null,
  });

  const post = async (url: string, body: unknown): Promise<Response | undefined> => {
    setBusy(true);
    setMessage(undefined);
    try {
      const res = await apiFetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (!res.ok) {
        const data = (await res.json().catch(() => ({}))) as { detail?: { detail?: string } | string };
        const reason = typeof data.detail === "object" ? data.detail?.detail : data.detail;
        setMessage(reason ? `Not saved: ${reason}` : `Not saved (HTTP ${res.status})`);
        return undefined;
      }
      return res;
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : "API unreachable");
      return undefined;
    } finally {
      setBusy(false);
    }
  };

  const saveNew = async () => {
    const res = await post(base(instrumentId), { name: name.trim(), inputs: values });
    if (!res) return;
    const created = (await res.json()) as { id: number };
    setName("");
    await qc.invalidateQueries({ queryKey: ["val", "scenarios", instrumentId] });
    onOpen({ id: created.id, name: name.trim() });
  };

  const saveVersion = async () => {
    if (openId === null) return;
    const res = await post(`${base(instrumentId)}/${openId}/versions`, { inputs: values });
    if (!res) return;
    await qc.invalidateQueries({ queryKey: ["val", "scenario", instrumentId, openId] });
    await qc.invalidateQueries({ queryKey: ["val", "scenarios", instrumentId] });
  };

  useEffect(() => {
    const latest = detail.data?.versions[0];
    if (latest) onLoad(latest.inputs);
  }, [detail.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const rows = list.data?.rows ?? [];
  const versions = detail.data?.versions ?? [];
  const columns: Column<ScenarioRow>[] = [
    { key: "name", label: "Scenario", field: (r) => ({ status: "ok", value: r.name, source: "", as_of: "" }), format: (s) => s, align: "left" },
    { key: "v", label: "Version", field: (r) => ({ status: "ok", value: r.latest_version === null ? "-" : `v${r.latest_version}`, source: "", as_of: "" }), format: (s) => s },
    { key: "fv", label: "Fair value / share", field: (r) => r.fair_value ?? { status: "unavailable", reason: "no version" }, format: price },
    {
      key: "open",
      label: "",
      field: (r) => ({ status: "ok", value: r.id === openId ? "open" : "", source: "", as_of: "" }),
      format: (s) => s,
      render: (r) => (
        <button type="button" onClick={() => onOpen({ id: r.id, name: r.name })} style={{ cursor: "pointer" }}>
          Open
        </button>
      ),
    },
  ];

  return (
    <Panel title="Saved scenarios" state={list.isError ? { kind: "error", status: "network", retryInS: 60 } : list.data ? { kind: "default" } : { kind: "loading" }}>
      <div style={{ display: "grid", gap: "6px", padding: "4px 8px" }}>
        <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
          <input aria-label="Scenario name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Scenario name" maxLength={60} style={{ font: "inherit", minWidth: 0, flex: "1 1 160px" }} />
          <button type="button" onClick={saveNew} disabled={busy || name.trim() === ""} style={{ cursor: "pointer" }}>
            Save as new scenario
          </button>
          {openId !== null && (
            <button type="button" onClick={saveVersion} disabled={busy} style={{ cursor: "pointer" }}>
              Save new version
            </button>
          )}
        </div>
        {message && (
          <p role="status" style={{ margin: 0, color: cssVar("text.message") }}>
            {message}
          </p>
        )}
        {rows.length === 0 ? (
          <p style={{ margin: 0, color: cssVar("text.muted") }}>No saved scenarios yet.</p>
        ) : (
          <DataTable caption="Saved scenarios" columns={columns} rows={rows} emptyMessage="No saved scenarios yet" />
        )}
        {openId !== null && versions.length > 0 && (
          <DataTable
            caption="Versions of the open scenario"
            columns={[
              { key: "v", label: "Version", field: (r: ScenarioVersion) => ({ status: "ok", value: `v${r.version}`, source: "", as_of: "" }), format: (s) => s },
              { key: "fv", label: "Fair value / share", field: (r: ScenarioVersion) => r.result.fair_value, format: price },
              { key: "eng", label: "Engine", field: (r: ScenarioVersion) => ({ status: "ok", value: r.engine_version, source: "", as_of: "" }), format: (s) => s },
              { key: "at", label: "Saved", field: (r: ScenarioVersion) => ({ status: "ok", value: r.saved_at.slice(0, 16).replace("T", " "), source: "", as_of: "" }), format: (s) => s },
            ]}
            rows={versions}
            emptyMessage="No versions"
          />
        )}
      </div>
    </Panel>
  );
}

const LINE_ITEMS: { key: string; label: string; colourToken: "chart.s1" | "chart.s2" | "chart.s3" | "chart.s4" }[] = [
  { key: "revenue", label: "Revenue", colourToken: "chart.s1" },
  { key: "ebit", label: "EBIT", colourToken: "chart.s2" },
  { key: "da", label: "D&A", colourToken: "chart.s3" },
  { key: "capex", label: "Capex", colourToken: "chart.s4" },
];

interface HistoryPoint {
  year: string;
  value: string | null;
  tag: string | null;
  accession: string | null;
}

function useLineItem(instrumentId: number, key: string) {
  return useQuery({
    queryKey: ["val", "history", instrumentId, key],
    queryFn: () => getJson<{ key: string; points: HistoryPoint[] }>(`/api/val/${instrumentId}/inputs/${key}/history`),
  });
}

/** One chart per filing line item: annual values from the filings, oldest to newest. Missing years are left out. */
export function LineItemsPanel({ instrumentId }: { instrumentId: number }) {
  return (
    <Panel title="Filing line items (annual)" state={{ kind: "default" }}>
      <div style={{ display: "grid", gap: "8px", padding: "4px 8px" }}>
        {LINE_ITEMS.map((item) => (
          <LineItemChart key={item.key} instrumentId={instrumentId} item={item} />
        ))}
      </div>
    </Panel>
  );
}

function LineItemChart({ instrumentId, item }: { instrumentId: number; item: (typeof LINE_ITEMS)[number] }) {
  const q = useLineItem(instrumentId, item.key);
  const points = (q.data?.points ?? [])
    .filter((p): p is HistoryPoint & { value: string } => p.value !== null)
    .slice()
    .reverse()
    .map((p) => [p.year, p.value] as [string, string]);
  if (q.isError) {
    return <p style={{ margin: 0, color: cssVar("text.muted") }}>{item.label}: history not available</p>;
  }
  if (points.length === 0) {
    return <p style={{ margin: 0, color: cssVar("text.muted") }}>{item.label}: no filing history stored</p>;
  }
  return (
    <div>
      <p style={{ margin: "0 0 2px", color: cssVar("text.label") }}>{item.label}</p>
      <LineChart ariaLabel={`${item.label} history`} series={[{ name: item.label, points, colourToken: item.colourToken }]} xType="time" yFormat={(s) => money(s)} height={120} />
    </div>
  );
}
