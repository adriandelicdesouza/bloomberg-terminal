// RATES: Rates and Curves (docs/spec/frontend/pages/RATES.md, issue 128). The UST par curve chart compares
// today with 1W and 1Y ago (or one chosen comparison, set by W / M / Y). Key rows open ECO <series>.
import type { ReactNode } from "react";

import { bp, rateRange, ratePct } from "../../format";
import { useDispatch, type MenuItem } from "../../design";
import type { PageProps } from "../../codes/registry";
import { Curve, type CurveSeries } from "../../charts";
import { cssVar } from "../../theme/tokens";
import type { CurveBody, KeyBody } from "../../api/schema.gen";
import { display, fromWire, type Val } from "../../api/val";
import { Cell, MarketPanel, MIN, Table, Text, useBodyLoaded, type Loaded } from "../markets/shared";

/** PROPOSED curve point. schema.gen.ts types CurveSetOut.points as Record<string, unknown>; the route is #112. */
export interface CurvePoint {
  tenor: string;
  years: string;
  yield: Val<string>;
}

export const COMPARISONS = ["1W", "1M", "1Y"] as const;
export type Comparison = (typeof COMPARISONS)[number];

const STYLE: Record<string, { colourToken: CurveSeries["colourToken"]; style?: CurveSeries["style"]; width?: number; label: string }> = {
  today: { colourToken: "chart.s1", width: 2, label: "Today" },
  "1W": { colourToken: "chart.s2", style: "dashed", label: "1W ago" },
  "1M": { colourToken: "chart.s4", style: "dashed", label: "1M ago" },
  "1Y": { colourToken: "chart.s3", label: "1Y ago" },
};

/** The curves to draw: today, plus the comparison names the query asked for (default 1W and 1Y).
 *  A comparison the API did not return is left out; the legend then has no entry for it. Points with a
 *  non-ok yield are not plotted. Nothing is interpolated. */
export function curveSeries(body: CurveBody, compare: string[]): CurveSeries[] {
  const out: CurveSeries[] = [];
  for (const c of body.curves) {
    const st = STYLE[c.name];
    if (!st) continue;
    if (c.name !== "today" && !compare.includes(c.name)) continue;
    const points = (c.points as unknown as CurvePoint[])
      .filter((p) => p.yield?.status === "ok")
      .map((p): [string, string, string] => [p.tenor, p.years, (p.yield as { value: string }).value]);
    out.push({ name: st.label, points, colourToken: st.colourToken, style: st.style, width: st.width });
  }
  return out;
}

export function CurveTable({ body }: { body: CurveBody }) {
  return (
    <Table caption="Treasury curve" head={["Tenor", "Yield", "1W Chg bp", "1Y Chg bp"]}>
      {body.rows.map((r, i) => (
        <tr key={i} data-row={11 + i}>
          <Text>
            {String(11 + i).padStart(2, "0")}) {display(fromWire(r.tenor), (t) => t)}
          </Text>
          <Cell v={fromWire(r.yield)} fmt={ratePct} />
          <Cell v={fromWire(r.chg_1w_bp)} fmt={(s) => bp(s)} colour="sign" />
          <Cell v={fromWire(r.chg_1y_bp)} fmt={(s) => bp(s)} colour="sign" />
        </tr>
      ))}
    </Table>
  );
}

/** Policy ranges arrive as "lo-hi" and print as "3.50-3.75"; single rates use ratePct. */
const keyValue = (s: string) => {
  const parts = s.split("-");
  const lo = parts[0];
  const hi = parts[1];
  return parts.length === 2 && lo && hi ? rateRange(lo, hi) : ratePct(s);
};

/** A link-like button that dispatches its command string, as typing it would. */
function CmdButton({ command, children }: { command: string; children: ReactNode }) {
  const dispatch = useDispatch();
  return (
    <button
      type="button"
      data-cmd={command}
      onClick={() => dispatch(command)}
      style={{ background: "none", border: 0, color: "inherit", font: "inherit", padding: 0, cursor: "pointer", textAlign: "left" }}
    >
      {children}
    </button>
  );
}

export function KeyTable({ body }: { body: KeyBody }) {
  return (
    <table style={{ width: "100%" }}>
      <caption className="sr-only">Key rates and spreads</caption>
      <thead>
        <tr>
          {["Rate", "Last", "Chg bp", "Source"].map((h) => (
            <th key={h} scope="col" style={{ textAlign: h === "Rate" ? "left" : "right", color: cssVar("text.label"), fontWeight: 400 }}>
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {body.rows.map((r, i) => (
          <tr key={r.series_id} data-row={31 + i}>
            <th scope="row" style={{ textAlign: "left", color: cssVar("text.value"), fontWeight: 400, padding: "1px 8px" }}>
              {String(31 + i).padStart(2, "0")}){" "}
              <CmdButton command={`ECO ${r.series_id}`}>{r.label}</CmdButton>
            </th>
            <Cell v={fromWire(r.value)} fmt={keyValue} />
            <Cell v={fromWire(r.chg_bp)} fmt={(s) => bp(s)} colour="sign" />
            <Text align="right">{r.source}</Text>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const COMPARE_MENU: MenuItem[] = [
  { label: "Compare with: 1W", command: "W" },
  { label: "Compare with: 1M", command: "M" },
  { label: "Compare with: 1Y", command: "Y" },
];

export function RatesView({ curve, keys, compare = ["1W", "1Y"] }: { curve: Loaded<CurveBody>; keys: Loaded<KeyBody>; compare?: string[] }) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
      <div style={{ flex: "3 1 560px" }}>
        <MarketPanel title="US Treasury Curve - Today vs 1W vs 1Y" menu={COMPARE_MENU} load={curve}>
          {(b) => {
            const series = curveSeries(b, compare);
            return (
              <>
                <Curve
                  ariaLabel="UST par curve, today and comparison curves"
                  height={260}
                  curves={series}
                  yFormat={ratePct}
                  state={series.length && series[0]?.points.length ? { kind: "default" } : { kind: "empty", message: "No curve stored" }}
                />
                <CurveTable body={b} />
              </>
            );
          }}
        </MarketPanel>
      </div>
      <div style={{ flex: "2 1 320px" }}>
        <MarketPanel title="Key Rates and Spreads" load={keys}>
          {(b) => <KeyTable body={b} />}
        </MarketPanel>
      </div>
    </div>
  );
}

const COMPARE_KEYS = new Set<string>(COMPARISONS);

export default function RatesPage({ route }: PageProps) {
  const params = new URLSearchParams(route.kind === "global" ? route.query : "");
  const requested = params.get("compare");
  const compare = requested && COMPARE_KEYS.has(requested) ? [requested] : ["1W", "1Y"];
  const curve = useBodyLoaded<CurveBody>(
    `rates-curve-${compare.join(",")}`,
    `/api/rates/curve?curve=ust_par&date=latest&compare=${compare.join(",")}`,
    { staleTime: 30 * MIN },
  );
  const keys = useBodyLoaded<KeyBody>("rates-key", "/api/rates/key", { staleTime: 30 * MIN });
  return (
    <>
      <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>W, M, Y compare · 0 reset · 31-40 open series in ECO</p>
      <RatesView curve={curve} keys={keys} compare={compare} />
    </>
  );
}
