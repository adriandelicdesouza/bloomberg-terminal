// RBAL: read-only Sharpe-improvement view (spec 04). Route: GET /api/pf/rebalance.
// Every number is a string from the API and is only formatted here, never computed.
// Nothing is booked; there are no order buttons.
import { useQuery } from "@tanstack/react-query";

import { getJson } from "../../api/client";
import { Panel, type PanelState } from "../../design";
import { compareDecimal } from "../../format";
import { cssVar } from "../../theme/tokens";
import { queryState } from "../shared/data";

const REFRESH_MS = 300_000;

export interface RbalChange {
  name: string;
  current: string;
  proposed: string;
  delta: string;
  current_usd: string;
  proposed_usd: string;
  delta_usd: string;
  reportable: boolean;
}

export interface RbalProposal {
  status: string;
  sharpe: string;
  current_sharpe: string;
  sharpe_change: string;
  turnover_one_way: string;
  notes: string[];
  changes: RbalChange[];
}

export interface ChartAsset {
  name: string;
  ret: string;
  vol: string;
  current: string;
  proposed: string;
  rebuild: string;
}

export interface ChartPoint {
  label: string;
  ret: string;
  vol: string;
  sharpe: string;
}

export interface ChartData {
  assets: ChartAsset[];
  portfolios: ChartPoint[];
  cash: { now: string; proposed: string; rebuild: string };
  path: { step: string; sharpe: string; turnover: string }[];
}

export interface RebalanceResponse {
  status: "ok" | "unavailable";
  chart?: ChartData;
  reason?: string;
  as_of?: string;
  rf_annual?: string;
  rf_source?: string;
  input_hash?: string;
  skipped_positions?: string[];
  excluded?: Record<string, string>;
  capped?: RbalProposal;
  full_rebuild?: RbalProposal;
  cost_note?: {
    fx_fee_rate: string;
    fx_fee_total: string | null;
    commission_total: string | null;
    trades: number;
    note: string;
  };
  current_realised_sharpe?: string | null;
  capped_realised_sharpe?: string | null;
  port_realised_sharpe?: { status: string; value?: string; reason?: string };
  sharpe_basis_note?: string;
  holdout?: {
    status: string;
    days: number;
    proposed_sharpe: string | null;
    current_sharpe: string | null;
    equal_weight_sharpe: string | null;
    margin: string;
  };
}

/** Format a stored decimal string with `places` decimals, shifting by `shift` powers of ten.
 * String arithmetic only: no float, no rounding error. Truncates to the places shown. */
export function fmtDecimal(value: string, shift: number, places: number): string {
  const neg = value.startsWith("-");
  const body = neg ? value.slice(1) : value;
  const [whole = "0", frac = ""] = body.split(".");
  const digits = whole + frac;
  const point = whole.length + shift;
  const padded = point <= 0 ? "0".repeat(-point + 1) + digits : digits + "0".repeat(Math.max(0, point - digits.length));
  const at = point <= 0 ? 1 : point;
  const intPart = padded.slice(0, at).replace(/^0+(?=\d)/, "") || "0";
  const decPart = (padded.slice(at) + "0".repeat(places)).slice(0, places);
  const isZero = /^0*$/.test(intPart + decPart);
  const sign = neg && !isZero ? "-" : "";
  return places > 0 ? `${sign}${intPart}.${decPart}` : `${sign}${intPart}`;
}

/** A stored fraction (0.125) as a percentage ("12.50%"). Zero never shows as "-0.00%". */
export function pct(fraction: string): string {
  return `${fmtDecimal(fraction, 2, 2)}%`;
}

/** A stored money value, two decimals, with thousands separators. */
export function money(value: string): string {
  const s = fmtDecimal(value, 0, 2);
  const neg = s.startsWith("-");
  const [i = "0", d = ""] = (neg ? s.slice(1) : s).split(".");
  const grouped = i.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${neg ? "-" : ""}$${grouped}.${d}`;
}

function Muted({ text }: { text: string }) {
  return <p style={{ color: cssVar("text.muted"), margin: "4px 8px", fontSize: "13px" }}>{text}</p>;
}

function Explain({ children }: { children: string }) {
  return <p style={{ color: cssVar("text.muted"), margin: "2px 8px 6px", fontSize: "12px" }}>{children}</p>;
}

/** Plain-English summary for the top of the panel. Only reads the API fields. */
export function summarise(data: RebalanceResponse): string {
  const c = data.capped;
  const h = data.holdout;
  if (!c) return "";
  const verdict =
    h?.status === "pass"
      ? "The out-of-sample test passed, so the suggestion beat both benchmarks on the last six months."
      : h?.status === "fail"
        ? "The out-of-sample test FAILED: on the last six months it did not beat both benchmarks by the required margin. Do not act on this suggestion."
        : "The out-of-sample test could not run, so this suggestion is unvalidated.";
  if (c.status !== "improved") {
    return `No change within the limits improves the Sharpe ratio. ${verdict}`;
  }
  const moves = c.changes.filter((x) => x.reportable && x.name !== "CASH");
  const sells = moves.filter((x) => x.delta.startsWith("-"));
  const buys = moves.filter((x) => !x.delta.startsWith("-"));
  const list = (xs: RbalChange[]) => xs.map((x) => x.name).join(", ") || "none";
  return (
    (data.port_realised_sharpe?.status === "ok"
      ? `Realised Sharpe, as PORT shows it, is ${fmtDecimal(data.port_realised_sharpe.value ?? "0", 0, 2)}. ` +
        (data.capped_realised_sharpe
          ? `On the same days, the suggested book's realised Sharpe is ${fmtDecimal(data.capped_realised_sharpe, 0, 2)}${data.current_realised_sharpe ? ` against ${fmtDecimal(data.current_realised_sharpe, 0, 2)} for the current weights` : ""}. `
          : "")
      : "") +
    `Estimated Sharpe (shrunk return estimates, ex-ante) goes from ${fmtDecimal(c.current_sharpe, 0, 2)} to ${fmtDecimal(c.sharpe, 0, 2)}. ` +
    `It suggests selling ${list(sells)} and buying ${list(buys)}, moving about ${pct(c.turnover_one_way)} of the book. ` +
    verdict
  );
}

function ProposalTable({ proposal }: { proposal: RbalProposal }) {
  const rows = proposal.changes
    .filter((c) => c.name === "CASH" || c.reportable)
    .slice()
    .sort((a, b) => compareDecimal(b.delta, a.delta));
  if (rows.length === 0) return <Muted text="No position changes by one percentage point or more." />;
  const th = { textAlign: "right" as const, padding: "2px 8px", fontWeight: 600 };
  return (
    <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
      <thead>
        <tr>
          <th style={{ textAlign: "left", padding: "2px 8px" }}>Holding</th>
          <th style={th}>Now</th>
          <th style={th}>Proposed</th>
          <th style={th}>Change</th>
          <th style={th}>Change in $</th>
          <th style={{ textAlign: "left", padding: "2px 8px" }}>Action</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((c) => {
          const up = !c.delta.startsWith("-");
          const colour = c.name === "CASH" ? cssVar("text.muted") : up ? cssVar("chart.s5") : cssVar("chart.s4");
          return (
            <tr key={c.name}>
              <td style={{ padding: "2px 8px" }}>{c.name}</td>
              <td style={{ textAlign: "right", padding: "2px 8px" }}>
                {pct(c.current)} <span style={{ color: cssVar("text.muted") }}>({money(c.current_usd)})</span>
              </td>
              <td style={{ textAlign: "right", padding: "2px 8px" }}>
                {pct(c.proposed)} <span style={{ color: cssVar("text.muted") }}>({money(c.proposed_usd)})</span>
              </td>
              <td style={{ textAlign: "right", padding: "2px 8px", color: colour, fontWeight: 600 }}>
                {up ? "+" : ""}
                {pct(c.delta)}
              </td>
              <td style={{ textAlign: "right", padding: "2px 8px", color: colour }}>
                {up ? "+" : ""}
                {money(c.delta_usd)}
              </td>
              <td style={{ padding: "2px 8px", color: colour }}>
                {c.name === "CASH" ? "keep as cash" : up ? "buy" : "sell"}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** Stored fraction to a number for drawing only. Display text still comes from the string fields. */
function toNum(value: string): number {
  // Bar geometry only: the number is never shown, summed or compared for a financial result.
  // eslint-disable-next-line no-restricted-syntax
  const n = Number(value);
  return Number.isFinite(n) ? n : 0;
}

/** Big headline figure: a label above a large value. */
function Kpi({ label, value, colour }: { label: string; value: string; colour?: string }) {
  return (
    <div style={{ flex: "1 1 180px", padding: "10px 12px", border: `1px solid ${cssVar("text.muted")}` }}>
      <div style={{ color: cssVar("text.muted"), fontSize: "13px" }}>{label}</div>
      <div style={{ fontSize: "56px", fontWeight: 700, lineHeight: 1.05, color: colour ?? cssVar("text.value") }}>{value}</div>
    </div>
  );
}

/** Grouped horizontal bars: current weight (muted) against proposed weight (accent) for each holding. */
export function WeightChart({ changes }: { changes: RbalChange[] }) {
  const rows = changes.filter((c) => c.name !== "CASH" && c.reportable);
  if (rows.length === 0) return null;
  const rowH = 44;
  const labelW = 90;
  const barW = 520;
  const maxW = Math.max(0.05, ...rows.flatMap((c) => [toNum(c.current), toNum(c.proposed)]));
  const scale = (v: number) => (Math.max(0, v) / maxW) * barW;
  const height = rows.length * rowH + 24;
  return (
    <svg role="img" aria-label="Current and proposed weight by holding" width="100%" viewBox={`0 0 ${labelW + barW + 90} ${height}`} style={{ maxWidth: "720px", display: "block", margin: "8px" }}>
      {rows.map((c, i) => {
        const y = 12 + i * rowH;
        const up = !c.delta.startsWith("-");
        const colour = up ? cssVar("chart.s5") : cssVar("chart.s4");
        return (
          <g key={c.name}>
            <text x={0} y={y + 16} fill={cssVar("text.value")} fontSize="16" fontWeight="700">{c.name}</text>
            <rect x={labelW} y={y} width={scale(toNum(c.current))} height={12} fill={cssVar("text.muted")} />
            <rect x={labelW} y={y + 16} width={scale(toNum(c.proposed))} height={12} fill={colour} />
            <text x={labelW + scale(toNum(c.proposed)) + 8} y={y + 27} fill={colour} fontSize="14" fontWeight="700">
              {pct(c.proposed)}
            </text>
          </g>
        );
      })}
      <text x={labelW} y={height - 2} fill={cssVar("text.muted")} fontSize="12">Grey: now. Coloured: proposed. Scale 0 to {pct(String(maxW))}.</text>
    </svg>
  );
}

/** Three bars for the out-of-sample test, with the pass line at the best benchmark plus the margin. */
export function HoldoutChart({ holdout }: { holdout: NonNullable<RebalanceResponse["holdout"]> }) {
  if (holdout.status === "unavailable" || holdout.proposed_sharpe === null) return null;
  const items = [
    { label: "Suggested", v: toNum(holdout.proposed_sharpe), colour: cssVar("chart.s5") },
    { label: "Current book", v: toNum(holdout.current_sharpe ?? "0"), colour: cssVar("text.muted") },
    { label: "Equal weight", v: toNum(holdout.equal_weight_sharpe ?? "0"), colour: cssVar("text.muted") },
  ];
  const barW = 420;
  const labelW = 130;
  const top = 12;
  const rowH = 34;
  const maxV = Math.max(0.5, ...items.map((i) => i.v));
  const scale = (v: number) => (Math.max(0, v) / maxV) * barW;
  const bench = Math.max(toNum(holdout.current_sharpe ?? "0"), toNum(holdout.equal_weight_sharpe ?? "0"));
  const passLine = bench + toNum(holdout.margin);
  const height = top + items.length * rowH + 22;
  return (
    <svg role="img" aria-label="Out-of-sample Sharpe ratios" width="100%" viewBox={`0 0 ${labelW + barW + 70} ${height}`} style={{ maxWidth: "640px", display: "block", margin: "8px" }}>
      {items.map((it, i) => {
        const y = top + i * rowH;
        return (
          <g key={it.label}>
            <text x={0} y={y + 16} fill={cssVar("text.value")} fontSize="15">{it.label}</text>
            <rect x={labelW} y={y} width={scale(it.v)} height={22} fill={it.colour} />
            <text x={labelW + scale(it.v) + 8} y={y + 16} fill={cssVar("text.value")} fontSize="15" fontWeight="700">
              {fmtDecimal(String(it.v), 0, 2)}
            </text>
          </g>
        );
      })}
      <line x1={labelW + scale(passLine)} x2={labelW + scale(passLine)} y1={top - 4} y2={top + items.length * rowH} stroke={cssVar("chart.s4")} strokeDasharray="5 4" strokeWidth="2" />
      <text x={labelW + scale(passLine) + 4} y={height - 4} fill={cssVar("chart.s4")} fontSize="12">
        Pass line {fmtDecimal(String(passLine), 0, 2)}
      </text>
    </svg>
  );
}

const PALETTE = ["chart.s1", "chart.s3", "chart.s5", "chart.s2", "chart.s4"] as const;

/** Before and after allocation: each row is one whole book, split into holdings and cash. */
export function AllocationChart({ chart }: { chart: ChartData }) {
  const rows = [
    { label: "Now", parts: chart.assets.map((a) => ({ name: a.name, w: toNum(a.current) })), cash: toNum(chart.cash.now) },
    { label: "Within limits", parts: chart.assets.map((a) => ({ name: a.name, w: toNum(a.proposed) })), cash: toNum(chart.cash.proposed) },
  ];
  const barW = 760;
  const labelW = 130;
  const rowH = 58;
  const height = rows.length * rowH + 40;
  return (
    <svg role="img" aria-label="Allocation now and proposed" width="100%" viewBox={`0 0 ${labelW + barW + 10} ${height}`} style={{ display: "block", margin: "8px", maxWidth: "940px" }}>
      {rows.map((r, i) => {
        const y = 10 + i * rowH;
        let x = labelW;
        const segs = [...r.parts, { name: "Cash", w: r.cash }];
        return (
          <g key={r.label}>
            <text x={0} y={y + 26} fill={cssVar("text.value")} fontSize="20" fontWeight="700">{r.label}</text>
            {segs.map((s, j) => {
              const width = Math.max(0, s.w) * barW;
              const fill = s.name === "Cash" ? cssVar("chart.axis") : cssVar(PALETTE[j % PALETTE.length] ?? "chart.s1");
              const el = (
                <g key={`${r.label}-${s.name}`}>
                  <rect x={x} y={y} width={width} height={36} fill={fill} />
                  {width > 70 && (
                    <text x={x + 6} y={y + 23} fill={cssVar("text.onAmber")} fontSize="14" fontWeight="700">
                      {s.name} {fmtDecimal(String(s.w * 100), 0, 1)}%
                    </text>
                  )}
                </g>
              );
              x += width;
              return el;
            })}
          </g>
        );
      })}
      <text x={labelW} y={height - 6} fill={cssVar("text.muted")} fontSize="12">Each bar is the whole book, 100 percent. Labels appear on segments wide enough to hold them.</text>
    </svg>
  );
}

/** Risk against return for each holding and each book. Points are placed by the API's own numbers. */
export function RiskReturnChart({ chart }: { chart: ChartData }) {
  const w = 760;
  const h = 360;
  const pad = 56;
  const xs = [...chart.assets.map((a) => toNum(a.vol)), ...chart.portfolios.map((p) => toNum(p.vol))];
  const ys = [...chart.assets.map((a) => toNum(a.ret)), ...chart.portfolios.map((p) => toNum(p.ret))];
  const xMax = Math.max(0.05, ...xs) * 1.1;
  const yMin = Math.min(0, ...ys);
  const yMax = Math.max(0.05, ...ys) * 1.1;
  const px = (v: number) => pad + (v / xMax) * (w - pad - 20);
  const py = (v: number) => h - pad - ((v - yMin) / (yMax - yMin)) * (h - pad - 20);
  const pcol = ["chart.s3", "chart.s1", "chart.s5", "chart.s2"] as const;
  return (
    <svg role="img" aria-label="Risk and return" width="100%" viewBox={`0 0 ${w} ${h}`} style={{ display: "block", margin: "8px", maxWidth: "820px" }}>
      <line x1={pad} x2={pad} y1={20} y2={h - pad} stroke={cssVar("chart.axis")} />
      <line x1={pad} x2={w - 20} y1={h - pad} y2={h - pad} stroke={cssVar("chart.axis")} />
      <text x={pad} y={16} fill={cssVar("text.muted")} fontSize="12">Expected return (annual)</text>
      <text x={w - 20} y={h - 12} textAnchor="end" fill={cssVar("text.muted")} fontSize="12">Volatility (annual)</text>
      {chart.assets.map((a) => (
        <g key={a.name}>
          <circle cx={px(toNum(a.vol))} cy={py(toNum(a.ret))} r={5} fill={cssVar("text.muted")} />
          <text x={px(toNum(a.vol)) + 8} y={py(toNum(a.ret)) + 4} fill={cssVar("text.secondary")} fontSize="13">{a.name}</text>
        </g>
      ))}
      {chart.portfolios.map((p, i) => (
        <g key={p.label}>
          <circle cx={px(toNum(p.vol))} cy={py(toNum(p.ret))} r={9} fill={cssVar(pcol[i % pcol.length] ?? "chart.s3")} />
          <text x={px(toNum(p.vol)) + 12} y={py(toNum(p.ret)) - 8} fill={cssVar(pcol[i % pcol.length] ?? "chart.s3")} fontSize="15" fontWeight="700">
            {p.label} {fmtDecimal(p.sharpe, 0, 2)}
          </text>
        </g>
      ))}
    </svg>
  );
}

/** Dual axis: Sharpe on the left in blue, turnover on the right in red, and a dashed line at the current Sharpe. */
export function PathChart({ chart }: { chart: ChartData }) {
  const w = 760;
  const h = 360;
  const pad = 60;
  const pts = chart.path;
  if (pts.length === 0) return null;
  const sharpe = pts.map((p) => toNum(p.sharpe));
  const turn = pts.map((p) => toNum(p.turnover));
  const sMin = Math.min(0, ...sharpe);
  const sMax = Math.max(0.1, ...sharpe) * 1.1;
  const tMax = Math.max(0.01, ...turn) * 1.1;
  const x = (i: number) => pad + (i / (pts.length - 1)) * (w - 2 * pad);
  const yS = (v: number) => h - pad - ((v - sMin) / (sMax - sMin)) * (h - 2 * pad);
  const yT = (v: number) => h - pad - (v / tMax) * (h - 2 * pad);
  const line = (vals: number[], y: (v: number) => number) => vals.map((v, i) => `${i === 0 ? "M" : "L"}${x(i)},${y(v)}`).join(" ");
  const refY = yS(sharpe[0] ?? 0);
  return (
    <svg role="img" aria-label="Sharpe ratio and turnover along the path to a full rebuild" width="100%" viewBox={`0 0 ${w} ${h}`} style={{ display: "block", margin: "8px", maxWidth: "820px" }}>
      <line x1={pad} x2={w - pad} y1={refY} y2={refY} stroke={cssVar("chart.s3")} strokeDasharray="6 5" />
      <line x1={pad} x2={pad} y1={pad / 2} y2={h - pad} stroke={cssVar("chart.s3")} />
      <line x1={w - pad} x2={w - pad} y1={pad / 2} y2={h - pad} stroke={cssVar("chart.s4")} />
      <line x1={pad} x2={w - pad} y1={h - pad} y2={h - pad} stroke={cssVar("chart.axis")} />
      <path d={line(sharpe, yS)} fill="none" stroke={cssVar("chart.s3")} strokeWidth={3} />
      <path d={line(turn, yT)} fill="none" stroke={cssVar("chart.s4")} strokeWidth={3} />
      {pts.map((p, i) => (
        <g key={p.step}>
          <circle cx={x(i)} cy={yS(toNum(p.sharpe))} r={5} fill={cssVar("chart.s3")} />
          <circle cx={x(i)} cy={yT(toNum(p.turnover))} r={5} fill={cssVar("chart.s4")} />
          <text x={x(i)} y={h - pad + 18} textAnchor="middle" fill={cssVar("text.muted")} fontSize="13">{fmtDecimal(p.step, 0, 0)}%</text>
        </g>
      ))}
      <text x={pad - 6} y={pad / 2 - 4} textAnchor="end" fill={cssVar("chart.s3")} fontSize="13" fontWeight="700">Sharpe</text>
      <text x={w - pad + 6} y={pad / 2 - 4} fill={cssVar("chart.s4")} fontSize="13" fontWeight="700">Turnover</text>
      <text x={pad} y={h - 8} fill={cssVar("text.muted")} fontSize="12">Share of the way from now to the full rebuild. Dashed line: Sharpe now.</text>
    </svg>
  );
}

function ProposalBlock({ title, explain, proposal }: { title: string; explain: string; proposal: RbalProposal }) {
  return (
    <div style={{ margin: "14px 8px 6px" }}>
      <h3 style={{ margin: "4px 0 4px", fontSize: "20px" }}>{title}</h3>
      <Explain>{explain}</Explain>
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", margin: "8px" }}>
        <Kpi label="Sharpe ratio now" value={fmtDecimal(proposal.current_sharpe, 0, 2)} />
        <Kpi label="Sharpe ratio proposed" value={fmtDecimal(proposal.sharpe, 0, 2)} colour={cssVar("chart.s5")} />
        <Kpi label="One-way turnover" value={pct(proposal.turnover_one_way)} />
      </div>
      <p style={{ margin: "2px 8px 8px", fontSize: "15px" }}>
        Sharpe ratio {fmtDecimal(proposal.current_sharpe, 0, 2)} now, {fmtDecimal(proposal.sharpe, 0, 2)} proposed. One-way turnover{" "}
        {pct(proposal.turnover_one_way)}.
      </p>
      {proposal.notes.map((n) => (
        <Muted key={n} text={n} />
      ))}
      <WeightChart changes={proposal.changes} />
      <ProposalTable proposal={proposal} />
    </div>
  );
}

/** The RBAL panel. Pure: takes the query state and the response, so it renders statically in tests. */
export function RebalancePanel({ state, data }: { state: PanelState; data?: RebalanceResponse }) {
  return (
    <Panel title="Rebalance (read only) ▾" state={state} flex="1 1 100%">
      {data && data.status === "unavailable" && <Muted text={data.reason ?? "Rebalance unavailable"} />}
      {data && data.status === "ok" && data.capped && data.full_rebuild && (
        <>
          <div style={{ margin: "8px", padding: "10px 12px", borderLeft: `4px solid ${cssVar("chart.s5")}` }}>
            <h3 style={{ margin: "0 0 6px", fontSize: "20px" }}>In short</h3>
            <p style={{ margin: "0 0 10px", fontSize: "16px", lineHeight: 1.45 }}>{summarise(data)}</p>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              <Kpi label="Sharpe now" value={fmtDecimal(data.capped.current_sharpe, 0, 2)} />
              <Kpi label="Sharpe suggested" value={fmtDecimal(data.capped.sharpe, 0, 2)} colour={cssVar("chart.s5")} />
              <Kpi
                label="Out-of-sample"
                value={data.holdout?.status === "pass" ? "PASS" : data.holdout?.status === "fail" ? "FAIL" : "n/a"}
                colour={data.holdout?.status === "pass" ? cssVar("chart.s5") : cssVar("chart.s4")}
              />
            </div>
          </div>
          <p style={{ margin: "4px 8px", fontSize: "12px", color: cssVar("text.muted") }}>
            As of {data.as_of}. Risk-free rate {pct(data.rf_annual ?? "0")} ({data.rf_source}). Nothing is booked. Input hash{" "}
            {data.input_hash?.slice(0, 12)}.
          </p>
          {data.chart && (
            <div style={{ margin: "14px 8px 6px" }}>
              <h3 style={{ margin: "4px 0 4px", fontSize: "22px" }}>Where the book sits</h3>
              <Explain>Each bar is the whole book. Grey is cash.</Explain>
              <AllocationChart chart={data.chart} />
              <h3 style={{ margin: "14px 0 4px", fontSize: "22px" }}>Risk and return</h3>
              <Explain>Small grey dots are single holdings. Large dots are books: now, within limits, full rebuild, and equal weight.</Explain>
              <RiskReturnChart chart={data.chart} />
              <h3 style={{ margin: "14px 0 4px", fontSize: "22px" }}>Sharpe and turnover along the path</h3>
              <Explain>From the current book to the full rebuild. Sharpe is on the blue left axis, turnover on the red right axis.</Explain>
              <PathChart chart={data.chart} />
            </div>
          )}
          <ProposalBlock
            title="Within limits"
            explain="Changes that keep each holding at or under 20% of the book, keep cash at or under 20%, and move no more than 20% of the book in one go. Only changes of one percentage point or more are listed."
            proposal={data.capped}
          />
          <div style={{ margin: "10px 8px 4px" }}>
            <h4 style={{ margin: "4px 0 2px" }}>Out-of-sample test</h4>
            <Explain>
              {`The suggestion is tested on the last 126 trading days, which the estimates never saw. It passes only if its Sharpe ratio beats both the current book and an equal-weight book by at least ${data.holdout?.margin ?? "0.10"}.`}
            </Explain>
            {data.holdout?.status === "unavailable" && <Muted text="Too few days for the test." />}
            {data.holdout && data.holdout.status !== "unavailable" && (
              <>
                <p style={{ margin: "2px 8px 6px", fontSize: "15px" }}>
                  <strong>{data.holdout.status === "pass" ? "PASSED" : "FAILED"}</strong> over {data.holdout.days} days. Suggested{" "}
                  {fmtDecimal(data.holdout.proposed_sharpe ?? "0", 0, 2)}, current {fmtDecimal(data.holdout.current_sharpe ?? "0", 0, 2)}, equal weight{" "}
                  {fmtDecimal(data.holdout.equal_weight_sharpe ?? "0", 0, 2)}.
                </p>
                <HoldoutChart holdout={data.holdout} />
              </>
            )}
          </div>
          <div style={{ margin: "10px 8px 4px" }}>
            <h4 style={{ margin: "4px 0 2px" }}>Estimated trading cost</h4>
            <Explain>A note only. It does not change the suggestion. Adrian's broker charges an FX fee on USD trades, on both buys and sells.</Explain>
            <p style={{ margin: "2px 8px", fontSize: "13px" }}>
              FX fee {data.cost_note ? pct(data.cost_note.fx_fee_rate) : ""}: {data.cost_note?.fx_fee_total ? money(data.cost_note.fx_fee_total) : "n/a"}.
              Commission: {data.cost_note?.commission_total ? money(data.cost_note.commission_total) : "not set"}. Trades: {data.cost_note?.trades ?? 0}.
            </p>
          </div>
          <ProposalBlock
            title="Full rebuild"
            explain="A complete new book with no limit on how much it moves. This is what the best book would look like from scratch, not a plan for the next trade."
            proposal={data.full_rebuild}
          />
          {data.excluded && Object.keys(data.excluded).length > 0 && (
            <Muted text={`Left out (not enough price history): ${Object.keys(data.excluded).join(", ")}`} />
          )}
          {data.skipped_positions && data.skipped_positions.length > 0 && (
            <Muted text={`Left out (no current price or short position): ${data.skipped_positions.length} holdings`} />
          )}
        </>
      )}
    </Panel>
  );
}

export function RebalanceTab() {
  const q = useQuery({
    queryKey: ["pf", "rebalance"],
    queryFn: () => getJson<RebalanceResponse>("/api/pf/rebalance"),
    refetchInterval: REFRESH_MS,
  });
  return (
    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "8px" }}>
      <RebalancePanel state={queryState(q)} data={q.data} />
    </div>
  );
}

export default RebalanceTab;
