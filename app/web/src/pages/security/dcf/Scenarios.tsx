// Saved DCF scenarios and filing line items for one equity (docs/spec/frontend/pages/SEC-DCF.md).
// A scenario is saved by the API from a what-if run. Opening one loads its latest inputs into the form.
// Line items are the filing history from /api/val/{id}/inputs/{key}/history, charted per year.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { apiFetch, ApiError, getJson } from "../../../api/client";
import type { Val } from "../../../api/val";
import { LineChart } from "../../../charts";
import { DataTable, Panel, type Column } from "../../../design";
import { price } from "../../../format";
import { percentTextToFraction } from "../../../format";
import { percentForChart } from "../../../charts/geometry";
import { cssVar } from "../../../theme/tokens";
import type { ChartApi } from "../../../charts/Chart";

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

interface DriverPoint {
  year: string;
  value: string | null;
}

interface DriverSeries {
  key: string;
  label: string;
  points: DriverPoint[];
}

function useDriverHistory(instrumentId: number) {
  return useQuery({
    queryKey: ["val", "drivers", instrumentId],
    queryFn: () => getJson<Val<{ drivers: DriverSeries[] }>>(`/api/val/${instrumentId}/drivers/history`),
  });
}

const percentText = (s: string) => `${s}%`;
const COLOURS = ["chart.s1", "chart.s2", "chart.s3", "chart.s4"] as const;

/** Drivers against their filing history. Each chart has a forecast level: drag it to set the
 *  what-if input for that driver. One level per driver, because the engine takes one value per driver. */
export function DriversPanel({ instrumentId, values, onChange }: { instrumentId: number; values: Record<string, string>; onChange: (key: string, value: string) => void }) {
  const q = useDriverHistory(instrumentId);
  const body = q.data && (q.data.status === "ok" || q.data.status === "stale") ? q.data.value : undefined;
  const unavailableReason = q.data && body === undefined ? (q.data as { reason?: string }).reason ?? "not available" : undefined;
  return (
    <Panel
      title="Assumptions: drivers against filing history ▾"
      state={q.isError ? { kind: "error", status: "network", retryInS: 60 } : q.data ? (body ? { kind: "default" } : { kind: "unavailable", reason: unavailableReason ?? "not available", source: "SEC companyfacts" }) : { kind: "loading" }}
    >
      {body && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", gap: "8px", padding: "4px 8px" }}>
          {body.drivers.map((d, i) => (
            <DriverChart
              key={d.key}
              driver={d}
              colour={COLOURS[i % COLOURS.length] ?? "chart.s1"}
              forecast={values[d.key]}
              onForecast={(v) => onChange(d.key, v)}
            />
          ))}
        </div>
      )}
    </Panel>
  );
}

function DriverChart({ driver, colour, forecast, onForecast }: { driver: DriverSeries; colour: (typeof COLOURS)[number]; forecast?: string; onForecast: (fraction: string) => void }) {
  const [api, setApi] = useState<ChartApi | null>(null);
  const onReady = useCallback((a: ChartApi) => setApi(a), []);
  const wrap = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const points = driver.points.filter((p): p is { year: string; value: string } => p.value !== null).map((p) => [p.year, p.value] as [string, string]);
  if (points.length === 0) {
    return <p style={{ margin: 0, color: cssVar("text.muted") }}>{driver.label}: no filing history stored</p>;
  }
  const level = forecast !== undefined && isDecimal(forecast) ? percentForChart(forecast) : undefined;
  const pixel = api && level !== undefined ? api.toPixel(level) : null;
  const onMove = (e: React.PointerEvent) => {
    if (!dragging.current || !api || !wrap.current) return;
    const y = api.fromPixel(e.clientY - wrap.current.getBoundingClientRect().top);
    if (y === null) return;
    onForecast(percentTextToFraction(y.toFixed(4)));
  };
  return (
    <div>
      <p style={{ margin: "0 0 2px", color: cssVar("text.label") }}>
        {driver.label}
        {forecast !== undefined && <span style={{ color: cssVar("text.value") }}> · forecast input {forecast}</span>}
      </p>
      <div ref={wrap} style={{ position: "relative" }}>
        <LineChart
          ariaLabel={`${driver.label} history`}
          series={[{ name: driver.label, points, colourToken: colour }]}
          xType="time"
          yFormat={percentText}
          height={140}
          onReady={onReady}
        />
        {pixel !== null && (
          <div
            role="slider"
            aria-label={`${driver.label} forecast level`}
            aria-valuenow={level}
            tabIndex={0}
            onPointerDown={(e) => {
              dragging.current = true;
              e.currentTarget.setPointerCapture(e.pointerId);
            }}
            onPointerMove={onMove}
            onPointerUp={() => (dragging.current = false)}
            onPointerCancel={() => (dragging.current = false)}
            style={{ position: "absolute", left: 0, right: 0, top: pixel - 6, height: 12, cursor: "ns-resize", touchAction: "none" }}
          >
            <div style={{ position: "absolute", left: 0, right: 0, top: 5, height: 2, background: cssVar("text.message") }} />
          </div>
        )}
      </div>
    </div>
  );
}

function isDecimal(text: string): boolean {
  return /^-?\d+(\.\d+)?$/.test(text.trim());
}
