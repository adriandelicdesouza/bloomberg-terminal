import { useEffect, useRef, useState } from "react";

import { UnavailableState } from "../design/EmptyState";
import { VisuallyHidden } from "../design/states";
import { cssVar } from "../theme/tokens";
import { buildTheme } from "./theme";

export type ChartState =
  | { kind: "default" }
  | { kind: "loading" }
  | { kind: "unavailable"; reason: string; source?: string; asOf?: string }
  | { kind: "empty"; message: string };

export interface DataTableSpec {
  columns: string[];
  rows: string[][]; // formatted strings, one per plotted point
}

export interface ChartProps {
  ariaLabel: string;
  height?: number;
  state?: ChartState;
  /** ECharts option, built by a pure builder from API points. */
  option: Record<string, unknown>;
  /** The plotted points as text, for screen readers and the "Show data" menu item. */
  table: DataTableSpec;
  showData?: boolean;
  /** Register a reset (page key 0). */
  onReady?: (api: ChartApi) => void;
}

/** Page-level control: reset zoom, and convert between y values and pixels (drag handles). */
export interface ChartApi {
  reset: () => void;
  /** Pixel offset from the top of the chart for a y value on the first y axis. */
  toPixel: (value: number) => number | null;
  /** The y value at a pixel offset from the top of the chart. */
  fromPixel: (pixel: number) => number | null;
  /** Pixel position of an (x, y) point: x as epoch ms on a time axis, y in the first axis. */
  toPixelXY: (x: number, value: number) => { x: number; y: number } | null;
  /** Called after each render, when axes are final. Positions computed earlier are stale. Returns unsubscribe. */
  subscribe: (listener: () => void) => () => void;
}

type Instance = {
  setOption: (o: unknown, notMerge?: boolean) => void;
  dispatchAction: (a: Record<string, unknown>) => void;
  on: (event: string, handler: () => void) => void;
  convertToPixel: (finder: Record<string, unknown>, value: number | number[]) => number[] | number | undefined;
  convertFromPixel: (finder: Record<string, unknown>, pixel: number) => number[] | number | undefined;
  resize: () => void;
  dispose: () => void;
};

/** Text of point `i` for the aria-live readout. */
export function readout(table: DataTableSpec, i: number): string {
  const row = table.rows[i];
  return row ? table.columns.map((c, j) => `${c} ${row[j] ?? ""}`).join(", ") : "";
}

export function HiddenTable({ table, caption, visible = false }: { table: DataTableSpec; caption: string; visible?: boolean }) {
  const tableEl = (
    <table style={{ color: cssVar("text.value") }}>
      <caption>{caption}</caption>
      <thead>
        <tr>
          {table.columns.map((c) => (
            <th key={c} scope="col">
              {c}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {table.rows.map((r, i) => (
          <tr key={i}>
            {r.map((v, j) => (
              <td key={j}>{v}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
  // Hidden data is wrapped in a clipped box: a <table> alone can still widen the page.
  return visible ? tableEl : <div className="sr-only">{tableEl}</div>;
}

/** Base chart: lazy ECharts, states, role=img, hidden data table, keyboard point stepping. */
export function Chart({ ariaLabel, height = 240, state = { kind: "default" }, option, table, showData = false, onReady }: ChartProps) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<Instance | null>(null);
  const [point, setPoint] = useState(-1);
  // ECharts loads asynchronously. `ready` is state so the option is applied the moment the instance exists,
  // not only on the next unrelated render (which is why charts appeared after a key press).
  const [ready, setReady] = useState(false);
  const listeners = useRef(new Set<() => void>());
  const drawn = state.kind === "default" || state.kind === "loading" || state.kind === "empty";

  useEffect(() => {
    if (!drawn || !el.current) return undefined;
    let disposed = false;
    let observer: ResizeObserver | undefined;
    void import("./echarts").then(({ echarts }) => {
      if (disposed || !el.current) return;
      const inst = echarts.init(el.current, buildTheme()) as unknown as Instance;
      chart.current = inst;
      inst.on("finished", () => listeners.current.forEach((l) => l()));
      // echarts measures its container once, at init. A page that is still laid out (or a
      // container that grows afterwards) left the chart blank until something else re-rendered
      // it. Re-measure whenever the container changes size, including its first layout.
      if (typeof ResizeObserver !== "undefined" && el.current) {
        observer = new ResizeObserver(() => inst.resize());
        observer.observe(el.current);
      }
      setReady(true);
      onReady?.({
        reset: () => inst.dispatchAction({ type: "dataZoom", start: 0, end: 100 }),
        // A disposed or not-yet-laid-out chart cannot convert; that is "no position", not an error.
        subscribe: (listener) => {
          listeners.current.add(listener);
          return () => {
            listeners.current.delete(listener);
          };
        },
        toPixel: (value) => {
          try {
            const px = inst.convertToPixel({ yAxisIndex: 0 }, value);
            return Array.isArray(px) ? (px[1] ?? null) : typeof px === "number" ? px : null;
          } catch {
            return null;
          }
        },
        toPixelXY: (x, value) => {
          try {
            const px = inst.convertToPixel({ xAxisIndex: 0, yAxisIndex: 0 }, [x, value]);
            return Array.isArray(px) && typeof px[0] === "number" && typeof px[1] === "number" ? { x: px[0], y: px[1] } : null;
          } catch {
            return null;
          }
        },
        fromPixel: (pixel) => {
          try {
            const v = inst.convertFromPixel({ yAxisIndex: 0 }, pixel);
            return typeof v === "number" ? v : null;
          } catch {
            return null;
          }
        },
      });
    });
    return () => {
      disposed = true;
      observer?.disconnect();
      chart.current?.dispose();
      chart.current = null;
      setReady(false);
    };
  }, [drawn, onReady]);

  useEffect(() => {
    if (!ready || !chart.current) return;
    const withAria = { ...option, aria: { enabled: true, label: { description: ariaLabel } } };
    // Loading and empty draw the axes without series.
    chart.current.setOption(state.kind === "default" ? withAria : { ...withAria, series: [] }, true);
  }, [ready, option, ariaLabel, state.kind]);

  if (state.kind === "unavailable") {
    return (
      <div style={{ minHeight: height }}>
        <UnavailableState reason={state.reason} source={state.source} asOf={state.asOf} />
        <HiddenTable table={table} caption={ariaLabel} />
      </div>
    );
  }

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const n = table.rows.length;
    if (!n) return;
    const next = e.key === "ArrowRight" ? Math.min(n - 1, point + 1) : Math.max(0, point < 0 ? 0 : point - 1);
    setPoint(next);
    chart.current?.dispatchAction({ type: "showTip", seriesIndex: 0, dataIndex: next });
  };

  return (
    <div style={{ position: "relative" }}>
      <div ref={el} role="img" aria-label={ariaLabel} tabIndex={0} onKeyDown={onKey} style={{ height, width: "100%" }} />
      {state.kind === "empty" && (
        <p style={{ position: "absolute", top: "40%", width: "100%", textAlign: "center", color: cssVar("text.muted"), margin: 0 }}>
          {state.message}
        </p>
      )}
      <VisuallyHidden>
        <span aria-live="polite">{point >= 0 ? readout(table, point) : ""}</span>
      </VisuallyHidden>
      <HiddenTable table={table} caption={ariaLabel} visible={showData} />
    </div>
  );
}
