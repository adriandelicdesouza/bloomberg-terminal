// Filing statements for one equity, charted in statement order (docs/spec/frontend/pages/SEC-DCF.md).
// One stacked chart per line item, in USD millions. The API gives the values; the browser only draws them.
import { useQuery } from "@tanstack/react-query";
import { Fragment, useCallback, useEffect, useReducer, useRef, useState } from "react";

import { apiFetch, getJson } from "../../../api/client";
import type { Val } from "../../../api/val";
import { LineChart } from "../../../charts";
import type { ChartApi } from "../../../charts/Chart";
import { epochMs, pctNumber, yearsAfter } from "../../../charts/geometry";
import { fractionToPercentText, percentTextToFraction, addDecimal } from "../../../format";
import { Panel, type PanelState } from "../../../design";
import { money } from "../../../format";
import { cssVar } from "../../../theme/tokens";

interface StatementPoint {
  year: string;
  value: string | null;
}

interface StatementLine {
  key: string;
  label: string;
  points: StatementPoint[];
  /** Historical mean and sample sd in USD m (null when fewer than two years). */
  band: { mean: string | null; sd: string | null; n: number };
}

interface StatementsBody {
  statements: { name: string; items: StatementLine[] }[];
  unit: string;
}

const COLOURS = ["chart.s1", "chart.s2", "chart.s3", "chart.s4"] as const;
/** Forecast years the DCF projects (matches the API's FORECAST_YEARS). */
const FORECAST_YEARS = 5;

/** Each driver is drawn under the statement line it belongs to. Its yearly forecast is set here. */
const DRIVER_AFTER: Record<string, { driver: string; label: string }> = {
  revenue: { driver: "growth", label: "Revenue growth (year on year)" },
  ebit: { driver: "ebit_margin", label: "Operating margin" },
  da: { driver: "da_pct", label: "D&A % of revenue" },
  capex: { driver: "capex_pct", label: "Capex % of revenue" },
};

export function StatementsPanel({
  instrumentId,
  paths,
  onPathChange,
}: {
  instrumentId: number;
  paths: Record<string, string[]>;
  onPathChange: (key: string, year: number, fraction: string) => void;
}) {
  const q = useQuery({
    queryKey: ["val", "statements", instrumentId],
    queryFn: () => getJson<Val<StatementsBody>>(`/api/val/${instrumentId}/statements/history`),
  });
  const drivers = useDriverHistory(instrumentId);
  // Forecast revenue, EBIT, D&A and capex implied by the current yearly drivers (server-computed).
  const projectionKey = JSON.stringify(paths);
  const projection = useQuery({
    queryKey: ["val", "projection", instrumentId, projectionKey],
    queryFn: async () => {
      const res = await apiFetch(`/api/val/${instrumentId}/projection`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths }),
      });
      return (await res.json()) as Val<{ lines: Record<string, { year: string; value: string | null }[]> }>;
    },
    enabled: Object.keys(paths).length > 0,
  });
  const forecastLines =
    projection.data && (projection.data.status === "ok" || projection.data.status === "stale") ? projection.data.value.lines : {};
  const body = q.data && (q.data.status === "ok" || q.data.status === "stale") ? q.data.value : undefined;
  const reason = q.data && body === undefined ? ((q.data as { reason?: string }).reason ?? "not available") : undefined;
  const state: PanelState = q.isError
    ? { kind: "error", status: "network", retryInS: 60 }
    : q.data
      ? body
        ? { kind: "default" }
        : { kind: "unavailable", reason: reason ?? "not available", source: "SEC companyfacts" }
      : { kind: "loading" };
  const driverBody = drivers.data && (drivers.data.status === "ok" || drivers.data.status === "stale") ? drivers.data.value : undefined;
  const driverByKey = new Map((driverBody?.drivers ?? []).map((d) => [d.key, d] as const));
  return (
    <Panel title="Filing statements (USD m) and forecast drivers ▾" state={state}>
      {body &&
        body.statements.map((st) => (
          <section key={st.name} aria-label={st.name} style={{ display: "grid", gap: "6px", padding: "4px 8px" }}>
            <p style={{ margin: 0, color: cssVar("text.label"), fontWeight: 500 }}>{st.name}</p>
            {st.items.map((item, i) => {
              const link = DRIVER_AFTER[item.key];
              const driver = link ? driverByKey.get(link.driver) : undefined;
              return (
                <Fragment key={item.key}>
                  <StatementChart
                    item={item}
                    colour={COLOURS[i % COLOURS.length] ?? "chart.s1"}
                    forecast={forecastLines[item.key]}
                  />
                  {link && driver && (
                    <DriverChart
                      driver={{ ...driver, label: link.label }}
                      colour={COLOURS[(i + 1) % COLOURS.length] ?? "chart.s2"}
                      path={paths[link.driver] ?? []}
                      onPoint={(year, fraction) => onPathChange(link.driver, year, fraction)}
                    />
                  )}
                </Fragment>
              );
            })}
          </section>
        ))}
    </Panel>
  );
}

function StatementChart({
  item,
  colour,
  forecast,
}: {
  item: StatementLine;
  colour: (typeof COLOURS)[number];
  forecast?: { year: string; value: string | null }[];
}) {
  const [api, setApi] = useState<ChartApi | null>(null);
  const onReady = useCallback((a: ChartApi) => setApi(a), []);
  // The band depends on the axes, which settle after each render: redraw when the chart finishes.
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  useEffect(() => (api ? api.subscribe(redraw) : undefined), [api]);
  const points = item.points.filter((p): p is { year: string; value: string } => p.value !== null).map((p) => [p.year, p.value] as [string, string]);
  if (points.length === 0) {
    return <p style={{ margin: 0, color: cssVar("text.muted") }}>{item.label}: not reported</p>;
  }
  const { mean, sd } = item.band;
  const top = api && mean !== null && sd !== null ? api.toPixel(pctNumber(mean) + pctNumber(sd)) : null;
  const bottom = api && mean !== null && sd !== null ? api.toPixel(pctNumber(mean) - pctNumber(sd)) : null;
  return (
    <div>
      <p style={{ margin: "0 0 1px", color: cssVar("text.muted"), fontSize: "12px" }}>{item.label}</p>
      <div style={{ position: "relative" }}>
        <LineChart
          ariaLabel={`${item.label} history, USD m`}
          series={[
            { name: item.label, points, colourToken: colour },
            ...(forecast && forecast.some((p) => p.value !== null)
              ? [{ name: `${item.label} forecast`, points: forecast.filter((p): p is { year: string; value: string } => p.value !== null).map((p) => [p.year, p.value] as [string, string]), colourToken: colour, style: "dashed" as const }]
              : []),
          ]}
          xType="time"
          yFormat={(v) => money(v)}
          height={170}
          xMax={horizon(points)}
          onReady={onReady}
        />
        {top !== null && bottom !== null && (
          <div
            aria-hidden="true"
            style={{
              position: "absolute",
              left: 0,
              right: 0,
              top: Math.min(top, bottom),
              height: Math.abs(bottom - top),
              background: `color-mix(in srgb, ${cssVar(colour)} 14%, transparent)`,
              pointerEvents: "none",
            }}
          />
        )}
      </div>
    </div>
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

/** Drivers against their filing history: history, a forecast point per year (drag each to set it),
 *  and a shaded band for the historical mean plus or minus one standard deviation. */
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
  const [entryOpen, setEntryOpen] = useState(false);
  const [drafts, setDrafts] = useState<Record<number, string>>({});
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
        <LineChart ariaLabel={`${driver.label} history and forecast`} series={series} xType="time" yFormat={percentText} height={210} onReady={onReady} xMax={horizon(history)} />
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
      <button
        type="button"
        aria-expanded={entryOpen}
        onClick={() => setEntryOpen((v) => !v)}
        style={{ margin: "2px 0 0", background: "none", border: 0, font: "inherit", padding: 0, cursor: "pointer", color: cssVar("text.label"), fontSize: "12px" }}
      >
        {entryOpen ? "Hide exact values ▴" : "Enter exact values ▾"}
      </button>
      {entryOpen && (
        <div role="group" aria-label={`${driver.label} exact values`} style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))", gap: "4px", marginTop: "4px" }}>
          {path.map((fraction, i) => {
            const shown = drafts[i] ?? fractionToPercentText(fraction);
            const valid = isDecimal(shown);
            return (
              <label key={i} style={{ display: "grid", gap: "1px", fontSize: "12px", color: cssVar("text.label") }}>
                {forecastDate(i).slice(0, 4)} %
                <input
                  inputMode="decimal"
                  value={shown}
                  aria-invalid={!valid}
                  onChange={(e) => {
                    const text = e.target.value;
                    setDrafts((d) => ({ ...d, [i]: text }));
                    if (isDecimal(text)) onPoint(i, percentTextToFraction(text.trim()));
                  }}
                  onBlur={() => setDrafts((d) => Object.fromEntries(Object.entries(d).filter(([k]) => k !== String(i))))}
                  style={{ font: "inherit", background: "transparent", color: cssVar("text.value"), border: `1px solid ${valid ? cssVar("text.label") : cssVar("text.message")}`, padding: "1px 4px", minWidth: 0 }}
                />
              </label>
            );
          })}
        </div>
      )}
    </div>
  );
}

/** A plain decimal typed by the user, e.g. "7.7" or "-0.25". */
function isDecimal(text: string): boolean {
  return /^-?\d+(\.\d+)?$/.test(text.trim());
}

/** Add two decimal fractions exactly (decimal text, no float). */
function addFraction(a: string, b: string): string {
  return addDecimal(a, b);
}

/** The last forecast date: the last reported point, moved forward by the forecast years. */
function horizon(points: [string, string][]): string | undefined {
  const last = points[points.length - 1]?.[0];
  return last === undefined ? undefined : yearsAfter(last, FORECAST_YEARS);
}
