// Saved DCF scenarios and filing line items for one equity (docs/spec/frontend/pages/SEC-DCF.md).
// A scenario is saved by the API from a what-if run. Opening one loads its latest inputs into the form.
// Line items are the filing history from /api/val/{id}/inputs/{key}/history, charted per year.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";

import { apiFetch, ApiError, getJson } from "../../../api/client";
import type { Val } from "../../../api/val";
import { LineChart } from "../../../charts";
import { DataTable, Panel, type Column } from "../../../design";
import { price } from "../../../format";
import { addDecimal, fractionToPercentText, percentTextToFraction } from "../../../format";
import { epochMs, pctNumber, yearsAfter } from "../../../charts/geometry";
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

/** Drivers the charts define, year by year. They are not separate form inputs. */
export const CHART_DRIVER_KEYS = ["growth", "ebit_margin", "da_pct", "capex_pct"] as const;

const base = (id: number) => `/api/val/${id}/scenarios`;

/** Stored inputs are one flat map; a yearly path value is keyed "growth[2]". Split it back. */
export function splitStored(flat: Record<string, string>): { inputs: Record<string, string>; paths: Record<string, string[]> } {
  const inputs: Record<string, string> = {};
  const byName: Record<string, Record<string, string>> = {};
  for (const [key, value] of Object.entries(flat)) {
    const m = /^(.+)\[(\d+)\]$/.exec(key);
    if (m && m[1] !== undefined && m[2] !== undefined) {
      (byName[m[1]] ??= {})[m[2].padStart(3, "0")] = value;
    } else {
      inputs[key] = value;
    }
  }
  const paths = Object.fromEntries(Object.entries(byName).map(([name, years]) => [name, Object.keys(years).sort().map((k) => years[k] ?? "")]));
  return { inputs, paths };
}

/** Saved scenarios of one security: list, open, save a new one, save a new version. */
export function ScenarioPanel({
  instrumentId,
  values,
  paths,
  openId,
  onOpen,
  onLoad,
}: {
  instrumentId: number;
  values: Record<string, string>;
  paths: Record<string, string[]>;
  openId: number | null;
  onOpen: (scenario: { id: number; name: string } | null) => void;
  /** Called with the open scenario's latest inputs and yearly paths, so the page shows them. */
  onLoad: (inputs: Record<string, string>, paths: Record<string, string[]>) => void;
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
    const res = await post(base(instrumentId), { name: name.trim(), inputs: values, paths });
    if (!res) return;
    const created = (await res.json()) as { id: number };
    setName("");
    await qc.invalidateQueries({ queryKey: ["val", "scenarios", instrumentId] });
    onOpen({ id: created.id, name: name.trim() });
  };

  const saveVersion = async () => {
    if (openId === null) return;
    const res = await post(`${base(instrumentId)}/${openId}/versions`, { inputs: values, paths });
    if (!res) return;
    await qc.invalidateQueries({ queryKey: ["val", "scenario", instrumentId, openId] });
    await qc.invalidateQueries({ queryKey: ["val", "scenarios", instrumentId] });
  };

  useEffect(() => {
    const latest = detail.data?.versions[0];
    if (latest) {
      const split = splitStored(latest.inputs);
      onLoad(split.inputs, split.paths);
    }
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
  band: { mean: string | null; sd: string | null; n: number };
}

function useDriverHistory(instrumentId: number) {
  return useQuery({
    queryKey: ["val", "drivers", instrumentId],
    queryFn: () => getJson<Val<{ drivers: DriverSeries[] }>>(`/api/val/${instrumentId}/drivers/history`),
  });
}

const percentText = (s: string) => `${s}%`;
const COLOURS = ["chart.s1", "chart.s2", "chart.s3", "chart.s4"] as const;

/** Drivers against their filing history: history, a forecast point per year (drag each to set it),
 *  and a shaded band for the historical mean plus or minus one standard deviation. */
export function DriversPanel({
  instrumentId,
  paths,
  onPathChange,
}: {
  instrumentId: number;
  paths: Record<string, string[]>;
  onPathChange: (key: string, year: number, fraction: string) => void;
}) {
  const q = useDriverHistory(instrumentId);
  const body = q.data && (q.data.status === "ok" || q.data.status === "stale") ? q.data.value : undefined;
  const unavailableReason = q.data && body === undefined ? (q.data as { reason?: string }).reason ?? "not available" : undefined;
  return (
    <Panel
      title="Assumptions: drivers against filing history ▾"
      state={q.isError ? { kind: "error", status: "network", retryInS: 60 } : q.data ? (body ? { kind: "default" } : { kind: "unavailable", reason: unavailableReason ?? "not available", source: "SEC companyfacts" }) : { kind: "loading" }}
    >
      {body && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(360px, 1fr))", gap: "8px", padding: "4px 8px" }}>
          {body.drivers.map((d, i) => (
            <DriverChart
              key={d.key}
              driver={d}
              colour={COLOURS[i % COLOURS.length] ?? "chart.s1"}
              path={paths[d.key] ?? []}
              onPoint={(year, fraction) => onPathChange(d.key, year, fraction)}
            />
          ))}
        </div>
      )}
    </Panel>
  );
}

function DriverChart({
  driver,
  colour,
  path,
  onPoint,
}: {
  driver: DriverSeries;
  colour: (typeof COLOURS)[number];
  path: string[];
  onPoint: (year: number, fraction: string) => void;
}) {
  const [api, setApi] = useState<ChartApi | null>(null);
  const onReady = useCallback((a: ChartApi) => setApi(a), []);
  const wrap = useRef<HTMLDivElement>(null);
  // Handle positions depend on the axes, which change when the option is applied: redraw after each render.
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  useEffect(() => (api ? api.subscribe(redraw) : undefined), [api]);
  const history = driver.points.filter((p): p is { year: string; value: string } => p.value !== null).map((p) => [p.year, p.value] as [string, string]);
  if (history.length === 0) {
    return <p style={{ margin: 0, color: cssVar("text.muted") }}>{driver.label}: no filing history stored</p>;
  }
  const last = history[history.length - 1]?.[0] ?? "";
  const forecastDate = (i: number) => yearsAfter(last, i + 1);
  const forecast = path.map((fraction, i) => [forecastDate(i), fractionToPercentText(fraction)] as [string, string]);
  const series = [
    { name: driver.label, points: history, colourToken: colour },
    ...(forecast.length > 0 ? [{ name: `${driver.label} forecast`, points: forecast, colourToken: colour, style: "dashed" as const }] : []),
  ];

  const pixelOf = (i: number) => {
    const fraction = path[i];
    if (!api || fraction === undefined) return null;
    return api.toPixelXY(epochMs(forecastDate(i)), pctNumber(fractionToPercentText(fraction)));
  };
  const band = driver.band ?? { mean: null, sd: null, n: 0 };
  const bandTop = api && band.mean !== null && band.sd !== null ? api.toPixel(pctNumber(band.mean) + pctNumber(band.sd)) : null;
  const bandBottom = api && band.mean !== null && band.sd !== null ? api.toPixel(pctNumber(band.mean) - pctNumber(band.sd)) : null;

  // A drag listens on the window while the button is held, so it keeps working when the pointer leaves the handle.
  const startDrag = (year: number) => {
    const move = (e: PointerEvent) => {
      if (!api || !wrap.current) return;
      const y = api.fromPixel(e.clientY - wrap.current.getBoundingClientRect().top);
      if (y === null) return;
      onPoint(year, percentTextToFraction(y.toFixed(4)));
    };
    const stop = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
      window.removeEventListener("pointercancel", stop);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
  };
  const onKey = (i: number) => (e: React.KeyboardEvent) => {
    const fraction = path[i];
    if (fraction === undefined || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    e.preventDefault();
    // Keyboard nudge: 0.25 percentage points per step, exact on the decimal text.
    const step = e.key === "ArrowUp" ? "0.0025" : "-0.0025";
    onPoint(i, addFraction(fraction, step));
  };

  return (
    <div>
      <p style={{ margin: "0 0 2px", color: cssVar("text.label") }}>{driver.label}</p>
      <div ref={wrap} style={{ position: "relative" }}>
        <LineChart ariaLabel={`${driver.label} history and forecast`} series={series} xType="time" yFormat={percentText} height={150} onReady={onReady} />
        {bandTop !== null && bandBottom !== null && (
          <div
            aria-hidden="true"
            style={{
              position: "absolute",
              left: 0,
              right: 0,
              top: Math.min(bandTop, bandBottom),
              height: Math.abs(bandBottom - bandTop),
              background: `color-mix(in srgb, ${cssVar(colour)} 14%, transparent)`,
              pointerEvents: "none",
            }}
          />
        )}
        {path.map((_, i) => {
          const p = pixelOf(i);
          if (!p) return null;
          return (
            <div
              key={i}
              role="slider"
              aria-label={`${driver.label} forecast ${forecastDate(i).slice(0, 4)}`}
              aria-valuetext={`${fractionToPercentText(path[i] ?? "0")}%`}
              tabIndex={0}
              onKeyDown={onKey(i)}
              onPointerDown={(e) => {
                e.preventDefault();
                startDrag(i);
              }}
              style={{
                position: "absolute",
                zIndex: 2,
                left: p.x - 7,
                top: p.y - 7,
                width: 14,
                height: 14,
                borderRadius: 7,
                background: cssVar(colour),
                cursor: "ns-resize",
                touchAction: "none",
              }}
            />
          );
        })}
      </div>
    </div>
  );
}

/** Add two decimal fractions exactly (decimal text, no float). */
function addFraction(a: string, b: string): string {
  return addDecimal(a, b);
}
